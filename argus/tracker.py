"""Pull-request tracker — keeps every open pull request and flags the payroll ones.

Argus watches three Bitbucket repositories and keeps every open pull request,
payroll or not, draft or not. The question it answers for the board: what is
about to go into the release, and which of it is payroll? Open pull requests
only — once one is merged it has shipped, and the board filters to OPEN.

Two ways a pull request is judged payroll, cheapest first:

  rules  the changed file paths against the repository's `pathPatterns`, and
         the title, description and source branch against its `keywords`.
         Paths come from the diffstat endpoint, so the diff itself is never
         downloaded.
  jev    for the PRs the rules did not match, `typesafe/jev` reads the title,
         description and file list and answers one typed question. Rules miss
         payroll that lives outside `apps/payroll/` — a pay-related field on a
         shared employee model, say — and this is what catches it.

A row is re-evaluated only when the source commit changes; a comment or a label
moving `updated_on` costs no API call. Non-payroll and draft rows stay in the
table with their flags, so the board can show them and the payroll filter can
hide them.

The token is the Bitbucket access token used by git, read from
BITBUCKET_TOKEN or the token file the SSH setup already keeps. Without one the
tracker stays off and logs it once.
"""

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import httpx

from . import jev
from .config import Repo, TrackerSettings
from .db import Database

logger = logging.getLogger(__name__)

API_ROOT = "https://api.bitbucket.org/2.0"
TOKEN_FILE = Path.home() / ".ssh" / "bitbucket_token.token"
HTTP_TIMEOUT_SECONDS = 25.0
MAX_PAGES = 3
DESCRIPTION_CHARS = 1200
MAX_FILES_IN_JEV_STATE = 50

# A PR is described to Jev the way a reviewer would: what it claims to do,
# which files it touches, where it is going.
JEV_QUESTIONS = {
    "payroll": {
        "type": "noul",
        "instructions": (
            "Does this pull request change payroll behaviour or payroll data — "
            "payroll calculation, pay items, payslips, deductions, statutory "
            "contributions, payroll reports, or the employee fields payroll reads? "
            "A migration, test or fixture for that code counts. Infrastructure, "
            "scheduling, attendance, leave and generic refactors that only happen "
            "to be in a payroll file do not."
        ),
    },
}


@dataclass(frozen=True)
class Verdict:
    """Why a pull request counts as payroll, and how sure the tracker is."""

    payroll: bool
    reason: str = ""  # "path", "summary" or "jev"
    paths: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)
    jev_payroll: float | None = None


def token() -> str | None:
    """The Bitbucket access token, from the environment or the SSH token file."""
    value = os.environ.get("BITBUCKET_TOKEN", "").strip()
    if value:
        return value
    try:
        for line in TOKEN_FILE.read_text().splitlines():
            if line.startswith("ACCESS_TOKEN="):
                return line.split("=", 1)[1].strip() or None
    except OSError:
        return None
    return None


def _normalise(value: str) -> str:
    return " ".join((value or "").lower().split())


def judge(
    pr: dict, paths: list[str], settings: TrackerSettings, path_patterns: tuple[str, ...]
) -> Verdict:
    """Apply the configured rules. No network, no model."""
    title = pr.get("title") or ""
    branch = (pr.get("source") or {}).get("branch", {}).get("name") or ""
    description = (pr.get("description") or "")[:DESCRIPTION_CHARS]
    summary_text = _normalise(" ".join((title, branch, description)))

    matched_terms = [term for term in settings.keywords if _normalise(term) in summary_text]
    matched_paths = [
        path
        for path in paths
        if any(_normalise(pattern) in _normalise(path) for pattern in path_patterns)
    ]

    if matched_paths:
        return Verdict(payroll=True, reason="path", paths=matched_paths, terms=matched_terms)
    if matched_terms:
        return Verdict(payroll=True, reason="summary", paths=[], terms=matched_terms)
    return Verdict(payroll=False)


async def ask_jev(pr: dict, paths: list[str]) -> float | None:
    """The model's probability that this PR is payroll, or None when it could not answer."""
    state = {
        "repo": pr.get("_repo", ""),
        "title": pr.get("title") or "",
        "description": (pr.get("description") or "")[:DESCRIPTION_CHARS],
        "source_branch": (pr.get("source") or {}).get("branch", {}).get("name") or "",
        "destination_branch": (pr.get("destination") or {}).get("branch", {}).get("name") or "",
        "files": paths[:MAX_FILES_IN_JEV_STATE],
    }
    if len(paths) > MAX_FILES_IN_JEV_STATE:
        state["files_omitted"] = len(paths) - MAX_FILES_IN_JEV_STATE

    request = {"model": jev.COMMANDCODE_MODEL, "state": state, "questions": JEV_QUESTIONS}
    try:
        body = await jev.ask(request)
    except Exception as error:
        logger.warning(
            "payroll classifier jev call failed repo=%s pr=%s error=%s",
            pr.get("_repo", ""), pr.get("id"), error,
        )
        return None
    return _payroll_probability(body) if body else None


def _payroll_probability(body: dict) -> float | None:
    answer = (body.get("answers") or {}).get("payroll")
    if not isinstance(answer, dict):
        return None
    value = answer.get("noul")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class Tracker:
    """Polls Bitbucket for new payroll pull requests and keeps the table current."""

    def __init__(self, settings: TrackerSettings, database: Database):
        self.settings = settings
        self.database = database
        self.last_poll_at: float | None = None
        self.last_poll_changed = 0
        self._task: asyncio.Task | None = None
        # One poll at a time: the refresh endpoint must not stack a second pass
        # on top of the timer's.
        self._lock = asyncio.Lock()
        self._warned_no_token = False

    def status(self) -> dict:
        return {
            "last_poll_at": self.last_poll_at,
            "last_poll_changed": self.last_poll_changed,
        }

    async def start(self) -> None:
        settings = self.settings
        if not settings.enabled:
            logger.info("payroll tracker disabled")
            return
        if not settings.repos:
            logger.info("payroll tracker enabled but watches no repositories")
            return
        if token() is None:
            logger.warning(
                "payroll tracker has no Bitbucket token (BITBUCKET_TOKEN or %s); staying off",
                TOKEN_FILE,
            )
            return
        if settings.jev and jev.transport() is None:
            logger.info("payroll classifier has no jev transport; path and keyword rules only")
        self._task = asyncio.create_task(self._run())
        logger.info(
            "payroll tracker watching %s every %ss",
            ", ".join(repo.name for repo in settings.repos),
            settings.interval_seconds,
        )

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("payroll tracker poll failed error=%s", error)
            await asyncio.sleep(self.settings.interval_seconds)

    async def poll_once(self) -> int:
        """One pass over every watched repository. Returns rows that changed."""
        async with self._lock:
            return await self._poll_once()

    async def _poll_once(self) -> int:
        settings = self.settings
        access_token = token()
        if access_token is None:
            # Env may have lost the token since start; say it once, not per poll.
            if not self._warned_no_token:
                logger.warning("payroll tracker has no Bitbucket token; poll skipped")
                self._warned_no_token = True
            return 0

        changed = 0
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        async with httpx.AsyncClient(
            headers=headers, timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True
        ) as client:
            for repo in settings.repos:
                # One unreachable repository must not cost the other two a poll.
                try:
                    changed += await self._poll_repo(client, repo, settings)
                except Exception as error:
                    logger.warning(
                        "payroll tracker repo poll failed repo=%s error=%s", repo.name, error
                    )

        self.last_poll_at = time.time()
        self.last_poll_changed = changed
        if changed:
            logger.info("payroll tracker updated %s row(s)", changed)
        return changed

    async def _poll_repo(
        self, client: httpx.AsyncClient, repo: Repo, settings: TrackerSettings
    ) -> int:
        changed = 0
        pull_requests = await self._list_pull_requests(client, repo.name, settings.lookback_days)
        for pr in pull_requests:
            pr["_repo"] = repo.name
            if pr.get("state") == "OPEN":
                # Drafts are tracked too; the board marks them, the payroll
                # filter's default still leaves them out.
                if await self._inspect(client, repo, pr, settings):
                    changed += 1
            elif self._close(repo, pr):
                changed += 1
        return changed

    def _close(self, repo: Repo, pr: dict) -> bool:
        """Apply a tracked pull request's exit from the open list.

        The row stays — merged payroll is what shipped, declined payroll was
        someone else's story — the board just stops listing it.
        """
        if self.database.get_pull_request(repo.name, pr["id"]) is None:
            return False
        return self.database.set_pull_request_state(repo.name, pr["id"], pr.get("state") or "")

    async def _list_pull_requests(
        self, client: httpx.AsyncClient, repo: str, lookback_days: int
    ) -> list[dict]:
        since = (date.today() - timedelta(days=lookback_days)).isoformat()
        url = f"{API_ROOT}/repositories/{repo}/pullrequests"
        # `state=` is ignored whenever `q` is present, so the states go in the
        # query itself. Merged and declined ones are listed only so a tracked
        # row can be closed; they never add a row of their own.
        params = {
            "q": (
                f"updated_on>={since} AND "
                '(state="OPEN" OR state="MERGED" OR state="DECLINED")'
            ),
            "sort": "-updated_on",
            "pagelen": 50,  # the endpoint rejects anything above this
            "fields": (
                "values.id,values.title,values.description.raw,values.state,values.draft,"
                "values.updated_on,values.author.display_name,"
                "values.source.branch.name,values.source.commit.hash,"
                "values.destination.branch.name,values.links.html.href,next"
            ),
        }
        pull_requests: list[dict] = []
        for _ in range(MAX_PAGES):
            response = await client.get(url, params=params)
            response.raise_for_status()
            body = response.json()
            pull_requests.extend(body.get("values") or [])
            next_url = body.get("next")
            if not next_url:
                break
            url, params = next_url, None
        return pull_requests

    async def _changed_paths(
        self, client: httpx.AsyncClient, repo: str, pr_id: int
    ) -> list[str]:
        url = f"{API_ROOT}/repositories/{repo}/pullrequests/{pr_id}/diffstat"
        paths: list[str] = []
        params = {"pagelen": 500, "fields": "values.new.path,values.old.path,next"}
        for _ in range(MAX_PAGES):
            response = await client.get(url, params=params)
            response.raise_for_status()
            body = response.json()
            for entry in body.get("values") or []:
                side = entry.get("new") or entry.get("old") or {}
                path = side.get("path")
                if path:
                    paths.append(path)
            next_url = body.get("next")
            if not next_url:
                break
            url, params = next_url, None
        return paths

    async def _inspect(
        self, client: httpx.AsyncClient, repo: Repo, pr: dict, settings: TrackerSettings
    ) -> bool:
        """Judge one pull request and store it, payroll or not."""
        commit = ((pr.get("source") or {}).get("commit") or {}).get("hash") or ""
        check = (
            self.database.get_payroll_check(repo.name, pr["id"], commit)
            if commit
            else None
        )
        # A cached verdict only short-circuits when it also has a row to update.
        # Verdicts from before rows were kept for every open PR have no row
        # (the old code deleted or skipped non-payroll ones), so they must fall
        # through and be re-judged once to store the row.
        row_exists = self.database.get_pull_request(repo.name, pr["id"]) is not None
        if check is not None and row_exists:
            # This exact code has already been judged. Refresh the metadata and
            # spend no API call on the diff or the model. The flags can still
            # flip, though: a draft can be published on the same commit.
            self.database.touch_pull_request(
                repo=repo.name,
                pr_id=pr["id"],
                title=pr.get("title") or "",
                author=((pr.get("author") or {}).get("display_name")) or "",
                state=pr.get("state") or "",
                updated_on=pr.get("updated_on") or "",
                payroll=check.payroll,
                draft=bool(pr.get("draft")),
            )
            return False

        paths = await self._changed_paths(client, repo.name, pr["id"])
        verdict = judge(pr, paths, settings, repo.path_patterns)

        # Recorded whether the model says yes or no: the rejected probabilities
        # are what would justify moving jevThreshold, and they cost the call anyway.
        probability: float | None = None
        if not verdict.payroll and settings.jev:
            probability = await ask_jev(pr, paths)
            if probability is not None and probability >= settings.jev_threshold:
                verdict = Verdict(payroll=True, reason="jev", jev_payroll=probability)

        self.database.record_payroll_check(
            repo=repo.name,
            pr_id=pr["id"],
            source_commit=commit,
            payroll=verdict.payroll,
            jev_payroll=probability,
        )

        # A non-payroll row is kept with payroll=0: the board shows every open
        # PR, and a force-push may take payroll files back out or put them in.
        return self.database.upsert_pull_request(
            repo=repo.name,
            pr_id=pr["id"],
            title=pr.get("title") or "",
            author=((pr.get("author") or {}).get("display_name")) or "",
            state=pr.get("state") or "",
            source_branch=((pr.get("source") or {}).get("branch") or {}).get("name") or "",
            destination_branch=(
                ((pr.get("destination") or {}).get("branch") or {}).get("name") or ""
            ),
            url=((pr.get("links") or {}).get("html") or {}).get("href") or "",
            source_commit=commit,
            updated_on=pr.get("updated_on") or "",
            file_count=len(paths),
            matched_paths=verdict.paths,
            matched_terms=verdict.terms,
            reason=verdict.reason,
            jev_payroll=verdict.jev_payroll if verdict.payroll else probability,
            payroll=verdict.payroll,
            draft=bool(pr.get("draft")),
        )
