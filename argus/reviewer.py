"""The self-review runner: one review at a time, driven by the reviewer agent.

The API enqueues a review row; one worker task drains the queue. A run is five
stages, each recorded on the row so `/api/status` and the board can say where it
is:

  fetch     update the clone's remote refs for the destination and source
            branch (for a local branch only the base is fetched). Never checks
            anything out in the user's working tree.
  worktree  add a detached worktree at the reviewed commit under /tmp, so the
            review sees exactly that commit and nothing else.
  agent     run the configured runner inside it, read-only: `claude -p` (default)
            or `opencode run --agent reviewer` (`review.runner`).
  parse     pull the JSON block out of the agent's prose into the columns.
  cleanup   remove the worktree and the run directory. The terminal row is
            written after this, so a finished run is never reported while its
            scratch directory is still on disk.

The run's exact cost and token counts are read from the agent's stream
(`parser.extract_usage` for opencode step-finish events, `extract_usage_claude`
for Claude's final result event) and written with the terminal row, so cost is
attributed per run instead of from the provider console.

Everything is subprocess argument lists — no shell — and the branch and commit
values are validated before they reach git because they originate in Bitbucket,
not here. A failure closes the row as `failed` and always removes the worktree.
"""

import asyncio
import json
import logging
import os
import re
import shutil
import signal
import time
from pathlib import Path

import httpx

from . import parser, tracker
from .config import EFFORTS, REQUEST_EFFORTS, Config, Repo, ReviewSettings
from .db import Database, Review
from .prompt import PROMPT_VERSION, build_prompt
from .reviewer_rules import REVIEWER_RULES

logger = logging.getLogger(__name__)

REVIEW_TMP_ROOT = Path("/tmp/opencode/argus-reviews")
FETCH_TIMEOUT_SECONDS = 180
GIT_TIMEOUT_SECONDS = 120
KILL_GRACE_SECONDS = 10
MAX_RESULT_CHARS = 200_000
MAX_ERROR_CHARS = 1000
TAIL_CHARS = 500
REF_RE = re.compile(r"^\S+$")

# Claude runs with an explicit toolset and no permission prompts (`dontAsk`):
# whatever is not allowed is denied. The deny list is belt and braces for the
# few Bash patterns that look like read-only git but are not.
CLAUDE_TOOLS = ("Read", "Grep", "Glob", "Bash")
READ_ONLY_GIT = (
    "diff", "log", "show", "status", "blame", "ls-files", "ls-tree", "rev-parse",
    "rev-list", "merge-base", "cat-file", "grep", "shortlog", "describe", "name-rev",
)
MUTATING_GIT = (
    "add", "commit", "push", "pull", "fetch", "checkout", "switch", "reset",
    "restore", "clean", "stash", "merge", "rebase", "cherry-pick", "revert", "rm",
    "mv", "tag", "branch", "worktree", "apply", "am", "config", "gc", "prune",
)
# Filters models pipe git output through.
READ_ONLY_FILTERS = ("head", "tail", "wc", "sort", "uniq")
CLAUDE_ALLOWED_TOOLS = ("Read", "Grep", "Glob") + tuple(
    pattern for cmd in READ_ONLY_FILTERS for pattern in (f"Bash({cmd})", f"Bash({cmd} *)")
) + tuple(
    pattern for sub in READ_ONLY_GIT for pattern in (f"Bash(git {sub})", f"Bash(git {sub} *)")
)
CLAUDE_DISALLOWED_TOOLS = (
    ("Edit", "Write", "NotebookEdit")
    + tuple(f"Bash(git {sub}:*)" for sub in MUTATING_GIT)
    + ("Bash(git * --output*)", "Bash(rm:*)", "Bash(mv:*)", "Bash(cp:*)",
       "Bash(sed -i:*)", "Bash(tee:*)", "Bash(curl:*)", "Bash(wget:*)")
)
# No user hooks (a global PreToolUse hook rewrites Bash through another tool),
# and only the repository's own project settings. `--bare` is not used: it would
# drop the OAuth login this machine authenticates with.
CLAUDE_SETTINGS = '{"disableAllHooks": true}'


class ReviewError(Exception):
    """A run that cannot produce a review. Expected, logged as WARNING."""


class ReviewTimeout(ReviewError):
    """A subprocess exceeded its budget and was killed."""


class ReviewConflict(Exception):
    """A review of this commit is already queued or running."""


class InvalidReviewOptions(ValueError):
    """A requested model or effort that Argus does not offer."""


# The in-flight run, or None. The API reads this as /api/status.running_review.
running_review: dict | None = None

_database: Database | None = None
_config: Config | None = None
_queue: asyncio.Queue[int] | None = None
_worker_task: asyncio.Task | None = None


# ── lifecycle ─────────────────────────────────────────────────────


async def start(database: Database, config: Config) -> None:
    """Start the single worker and close rows a previous process orphaned."""
    global _database, _config, _queue, _worker_task
    _database, _config = database, config
    abandoned = database.abandon_incomplete_reviews("orphaned by restart")
    if abandoned:
        logger.warning("review runner closed %s orphaned run(s) on start", abandoned)
    if _worker_task is not None:
        return
    _queue = asyncio.Queue()
    _worker_task = asyncio.create_task(_worker_loop())
    logger.info("review runner started model=%s", config.review.model)


async def stop() -> None:
    global _worker_task
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None


async def _worker_loop() -> None:
    assert _queue is not None
    while True:
        review_id = await _queue.get()
        try:
            await _run_job(review_id)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # a bug in the runner, not in the review
            logger.warning("review worker failed review=%s error=%s", review_id, error)
        finally:
            _queue.task_done()


# ── enqueue ───────────────────────────────────────────────────────


def stored_model(
    settings: ReviewSettings, model: str | None = None, effort: str | None = None
) -> str:
    """The `model` column for a new run: `<model>#<effort>`.

    Raises InvalidReviewOptions for a model or effort outside what is offered.
    Opencode keeps its configured model string (which carries its own effort);
    a requested model or effort is ignored there. For Claude the effort may be
    "auto", which `_run_job` resolves once the size of the change is known.
    """
    if effort is not None and effort not in REQUEST_EFFORTS:
        raise InvalidReviewOptions(
            f"effort must be one of {', '.join(REQUEST_EFFORTS)}, got {effort!r}"
        )
    if settings.runner != "claude":
        return settings.model
    chosen = model or settings.model
    if chosen not in settings.models:
        raise InvalidReviewOptions(
            f"model must be one of {', '.join(settings.models)}, got {chosen!r}"
        )
    return f"{chosen}#{effort or 'auto'}"


def resolve_effort(
    effort: str, settings: ReviewSettings, files: int, lines: int
) -> str:
    """Auto is medium, or high for a big change; an explicit effort stays."""
    if effort in EFFORTS:
        return effort
    big_files = settings.auto_high_files > 0 and files > settings.auto_high_files
    big_lines = settings.auto_high_lines > 0 and lines > settings.auto_high_lines
    return "high" if big_files or big_lines else "medium"


def enqueue(
    repo: str,
    pr_id: int,
    source_commit: str,
    force: bool,
    model: str | None = None,
    effort: str | None = None,
) -> tuple[Review, bool]:
    """Queue a PR review or reuse a finished one. True when a row was created."""
    if _database is None or _config is None or _queue is None:
        raise RuntimeError("review runner is not started")
    chosen_model = stored_model(_config.review, model, effort)

    published = _database.get_reviews_for_commit(repo, pr_id, source_commit)
    for review in published:
        if review.status in ("queued", "running"):
            raise ReviewConflict(f"review {review.id} is already {review.status}")
    if not force:
        done = next((review for review in published if review.status == "done"), None)
        if done is not None:
            return done, False

    review = _database.create_review(
        repo=repo,
        pr_id=pr_id,
        source_commit=source_commit,
        model=chosen_model,
        prompt_version=PROMPT_VERSION,
    )
    _queue.put_nowait(review.id)
    logger.info(
        "review queued review=%s repo=%s pr=%s commit=%s run=%s",
        review.id, repo, pr_id, source_commit, review.run_no,
    )
    return review, True


def enqueue_local(
    repo: str,
    branch: str,
    base_branch: str,
    source_commit: str,
    force: bool,
    model: str | None = None,
    effort: str | None = None,
) -> tuple[Review, bool]:
    """Queue a local branch review or reuse a finished one. True when created."""
    if _database is None or _config is None or _queue is None:
        raise RuntimeError("review runner is not started")
    chosen_model = stored_model(_config.review, model, effort)

    published = _database.get_local_reviews_for_commit(
        repo, branch, source_commit, base_branch
    )
    for review in published:
        if review.status in ("queued", "running"):
            raise ReviewConflict(f"review {review.id} is already {review.status}")
    if not force:
        done = next((review for review in published if review.status == "done"), None)
        if done is not None:
            return done, False

    review = _database.create_review(
        repo=repo,
        target_kind="local",
        branch=branch,
        base_branch=base_branch,
        source_commit=source_commit,
        model=chosen_model,
        prompt_version=PROMPT_VERSION,
    )
    _queue.put_nowait(review.id)
    logger.info(
        "review queued review=%s repo=%s branch=%s base=%s commit=%s run=%s",
        review.id, repo, branch, base_branch, source_commit, review.run_no,
    )
    return review, True


# ── one run ───────────────────────────────────────────────────────


async def _run_job(review_id: int) -> None:
    global running_review
    assert _database is not None and _config is not None
    database = _database

    review = database.get_review(review_id)
    if review is None:
        logger.warning("review runner found no row review=%s", review_id)
        return
    pull_request = None
    if review.target_kind == "pr":
        pull_request = database.get_pull_request(review.repo, review.pr_id)
        if pull_request is None:
            message = "pull request row missing"
            _fail(review_id, message, time.time())
            logger.warning(
                "review failed review=%s repo=%s %s error=%s",
                review_id, review.repo, _subject(review), message,
            )
            return

    repository = _configured_repo(review.repo)
    if repository is None:
        message = f"repository {review.repo!r} is not configured"
        _fail(review_id, message, time.time())
        logger.warning(
            "review failed review=%s repo=%s %s error=%s",
            review_id, review.repo, _subject(review), message,
        )
        return

    started_at = time.time()
    running_review = {
        "review_id": review.id,
        "repo": review.repo,
        "target_kind": review.target_kind,
        "subject_key": review.subject_key,
        "pr_id": review.pr_id,
        "branch": review.branch or None,
        "base_branch": review.base_branch or None,
        "stage": "fetch",
        "started_at": started_at,
        "model": review.model,
    }
    database.update_review(
        review_id, status="running", stage="fetch", started_at=started_at, error=""
    )
    logger.info(
        "review started review=%s repo=%s %s commit=%s",
        review_id, review.repo, _subject(review), review.source_commit,
    )

    worktree = REVIEW_TMP_ROOT / f"run-{review_id}" / "wt"
    run_dir = worktree.parent
    local_path = repository.local_path
    worktree_added = False

    # The outcome is captured, not written: `finally` removes the worktree first
    # and then records exactly one terminal row, so the board never shows a
    # finished run whose scratch directory still exists.
    terminal: dict = {}
    usage_columns: dict = {}
    findings = 0

    try:
        if review.target_kind == "local":
            destination = _validate_ref(review.base_branch, "base branch")
            source = _validate_ref(review.branch, "branch")
            commit = _validate_ref(review.source_commit, "source commit")
            # The local source commit already exists; only the base needs the
            # remote-tracking ref refreshed.
            await _git(
                local_path,
                ["fetch", "origin", destination],
                FETCH_TIMEOUT_SECONDS,
            )
        else:
            assert pull_request is not None
            destination = _validate_ref(pull_request.destination_branch, "destination branch")
            source = _validate_ref(pull_request.source_branch, "source branch")
            commit = _validate_ref(review.source_commit, "source commit")
            await _git(
                local_path,
                ["fetch", "origin", destination, source],
                FETCH_TIMEOUT_SECONDS,
            )

        _stage(review_id, "worktree")
        run_dir.mkdir(parents=True, exist_ok=True)
        await _git(
            local_path,
            ["worktree", "add", "--detach", str(worktree), commit],
            GIT_TIMEOUT_SECONDS,
        )
        worktree_added = True
        full_commit = (await _git(worktree, ["rev-parse", "HEAD"], GIT_TIMEOUT_SECONDS)).strip()
        if not full_commit:
            raise ReviewError("could not resolve the reviewed commit")

        changed = await _git(
            local_path,
            ["diff", "--name-only", f"origin/{destination}...{commit}"],
            GIT_TIMEOUT_SECONDS,
        )
        changed_files = [line.strip() for line in changed.splitlines() if line.strip()]
        if not changed_files:
            raise ReviewError(f"empty diff origin/{destination}...{commit}")

        run_model = review.model
        if _config.review.runner == "claude":
            changed_lines = await _changed_lines(local_path, destination, commit)
            run_model = _resolve_run_model(
                review.model, _config.review, len(changed_files), changed_lines
            )
            if run_model != review.model:
                # Written before the agent starts, so the UI shows what ran.
                database.update_review(review_id, model=run_model)
            if running_review is not None:
                running_review["model"] = run_model
                logger.info(
                    "review effort resolved review=%s model=%s files=%s lines=%s",
                    review_id, run_model, len(changed_files), changed_lines,
                )

        if review.target_kind == "local":
            description = ""
        else:
            assert pull_request is not None
            description = await _fetch_description(review.repo, review.pr_id)
        commit_messages = await _fetch_commit_messages(local_path, destination, commit)

        _stage(review_id, "agent")
        if review.target_kind == "local":
            prompt = build_prompt(
                repo=review.repo,
                target_kind="local",
                pr_id=None,
                title=source,
                url="",
                author="",
                source_branch=source,
                destination_branch=destination,
                source_commit=full_commit,
                description=description,
                changed_files=changed_files,
                commit_messages=commit_messages,
            )
        else:
            assert pull_request is not None
            prompt = build_prompt(
                repo=review.repo,
                pr_id=review.pr_id,
                title=pull_request.title,
                url=pull_request.url,
                author=pull_request.author,
                source_branch=pull_request.source_branch,
                destination_branch=pull_request.destination_branch,
                source_commit=full_commit,
                description=description,
                changed_files=changed_files,
                commit_messages=commit_messages,
            )
        returncode, stdout, stderr = await _run_agent(
            worktree, prompt, _config.review.timeout_seconds
        )
        # Read the exact usage before judging the outcome: a run that produced
        # an unparseable report still spent the tokens. A run that failed before
        # the agent started leaves the columns untouched (unknown, not free).
        if _config.review.runner == "claude":
            usage_columns = _usage_columns(parser.extract_usage_claude(stdout))
            text = parser.extract_text_claude(stdout)
        else:
            usage_columns = _usage_columns(parser.extract_usage(stdout))
            text = parser.extract_text(stdout)
        if returncode != 0 and not text.strip():
            raise ReviewError(
                f"{_config.review.runner} exited {returncode}: "
                f"{_tail_text(stderr or stdout)}"
            )

        _stage(review_id, "parse")
        result_text = _cap_result(text)
        result = parser.parse_review(result_text)
        if not result.ok or result.data is None:
            terminal = {
                "status": "parse_failed",
                "result_text": result_text,
                "error": "json block missing/unparseable",
                **usage_columns,
            }
            return

        data = result.data
        findings = len(data["findings"])
        terminal = {
            "status": "done",
            "result_text": result_text,
            "risk_model": data["risk"] or "",
            "risk_effective": data["risk_effective"] or "",
            "risk_reason": data["risk_reason"],
            "uat_json": json.dumps(data["uat"]),
            "findings_json": json.dumps(data["findings"]),
            "findings_source": result.findings_source,
            "ticket_gaps_json": json.dumps(data["ticket_gaps"]),
            "tests": data["tests"],
            "not_verified": data["not_verified"],
            "error": "",
            **usage_columns,
        }
    except asyncio.CancelledError:
        terminal = {
            "status": "failed", "error": "cancelled at shutdown", **usage_columns
        }
        raise
    except ReviewError as error:
        terminal = {"status": "failed", "error": str(error), **usage_columns}
    except Exception as error:
        terminal = {
            "status": "failed",
            "error": f"{type(error).__name__}: {error}",
            **usage_columns,
        }
    finally:
        _stage(review_id, "cleanup")
        try:
            await _cleanup_worktree(local_path, worktree, run_dir, worktree_added)
        finally:
            # Cleanup must not be able to swallow the outcome: the row is closed
            # exactly once, after the worktree is gone (or its removal failed).
            _finish(review, terminal, started_at, findings)
            running_review = None


async def _changed_lines(local_path: Path, destination: str, commit: str) -> int:
    """Added plus deleted lines of the reviewed range; 0 if it cannot be counted."""
    try:
        output = await _git(
            local_path,
            ["diff", "--numstat", f"origin/{destination}...{commit}"],
            GIT_TIMEOUT_SECONDS,
        )
    except Exception as error:
        logger.warning("review diff size failed range=%s error=%s", commit, error)
        return 0
    total = 0
    for line in output.splitlines():
        added, _, rest = line.partition("\t")
        deleted = rest.partition("\t")[0]
        if added.isdigit() and deleted.isdigit():  # binary files show "-"
            total += int(added) + int(deleted)
    return total


def _resolve_run_model(
    stored: str, settings: ReviewSettings, files: int, lines: int
) -> str:
    """`<model>#auto` becomes `<model>#medium|high`; anything else is unchanged."""
    model, _, effort = stored.partition("#")
    if effort not in REQUEST_EFFORTS:
        effort = "auto"
    return f"{model}#{resolve_effort(effort, settings, files, lines)}"


# ── stages ────────────────────────────────────────────────────────


def _stage(review_id: int, stage: str) -> None:
    """Record progress on the row and on the live status."""
    assert _database is not None
    _database.update_review(review_id, stage=stage)
    if running_review is not None and running_review["review_id"] == review_id:
        running_review["stage"] = stage


def _terminal(started_at: float) -> dict:
    done_at = time.time()
    return {"finished_at": done_at, "duration_sec": round(done_at - started_at, 2)}


def _usage_columns(usage: dict) -> dict:
    """The review columns holding one run's captured cost and token counts."""
    return {"cost_usd": usage["cost_usd"], "tokens_json": json.dumps(usage["tokens"])}


def _fail(review_id: int, message: str, started_at: float) -> None:
    """Close a row as failed. Nothing here may raise on the failure path."""
    assert _database is not None
    try:
        _database.update_review(
            review_id,
            status="failed",
            error=message[:MAX_ERROR_CHARS],
            **_terminal(started_at),
        )
    except Exception as error:  # pragma: no cover - a broken database is fatal
        logger.warning("review could not record failure review=%s error=%s", review_id, error)


def _finish(review: Review, terminal: dict, started_at: float, findings: int) -> None:
    """Write the one terminal row for a started run, once cleanup is done.

    `terminal` is the outcome captured by the run: the update columns for a
    `done` or `parse_failed` run, or just `status`/`error` for a failure. An
    empty capture means the run ended in a way the runner did not anticipate.
    """
    assert _database is not None
    outcome = {"status": "failed", "error": "review ended without a result"}
    outcome.update(terminal)
    error = str(outcome.pop("error", "") or "")[:MAX_ERROR_CHARS]
    try:
        _database.update_review(
            review.id,
            stage="cleanup",
            error=error,
            **_terminal(started_at),
            **outcome,
        )
    except Exception as caught:  # pragma: no cover - a broken database is fatal
        logger.warning(
            "review could not record outcome review=%s error=%s", review.id, caught
        )
        return

    if outcome["status"] == "done":
        logger.info(
            "review done review=%s repo=%s %s risk=%s findings=%s duration=%ss",
            review.id, review.repo, _subject(review),
            outcome["risk_effective"] or "-",
            findings, round(time.time() - started_at, 1),
        )
    elif outcome["status"] == "parse_failed":
        logger.warning(
            "review parse failed review=%s repo=%s %s",
            review.id, review.repo, _subject(review),
        )
    else:
        logger.warning(
            "review failed review=%s repo=%s %s error=%s",
            review.id, review.repo, _subject(review), error,
        )


def _subject(review: Review) -> str:
    if review.target_kind == "local":
        return f"branch={review.branch} base={review.base_branch}"
    return f"pr={review.pr_id}"


def _configured_repo(name: str) -> Repo | None:
    assert _config is not None
    return next((repo for repo in _config.tracker.repos if repo.name == name), None)


def _validate_ref(value: str, label: str) -> str:
    """Reject anything that is not a plain git ref or commit id.

    The values come from Bitbucket through the database; a leading dash,
    whitespace or `..` are the shapes that turn a ref into an option or a path.
    """
    ref = value or ""
    if not ref or ref.startswith("-") or ".." in ref or not REF_RE.match(ref):
        raise ReviewError(f"invalid {label} {value!r}")
    return ref


async def _fetch_description(repo: str, pr_id: int) -> str:
    """The PR description, for prompt context. Missing is not fatal."""
    access_token = tracker.token()
    if access_token is None:
        return ""
    url = f"{tracker.API_ROOT}/repositories/{repo}/pullrequests/{pr_id}"
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(
            headers=headers,
            timeout=tracker.HTTP_TIMEOUT_SECONDS,
            follow_redirects=True,
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json().get("description") or ""
    except Exception as error:
        logger.warning(
            "review description fetch failed repo=%s pr=%s error=%s", repo, pr_id, error
        )
        return ""


async def _fetch_commit_messages(local_path: Path, destination: str, commit: str) -> str:
    """The subjects and bodies of the commits in the reviewed range.

    Commit messages explain intent — which is often the difference between a
    correct-looking change and a wrong one — but are never worth failing a
    review over: any failure yields an empty string and the prompt says (none).
    """
    try:
        output = await _git(
            local_path,
            [
                "log",
                "--reverse",
                "--format=%s%n%b%x1e",
                f"origin/{destination}...{commit}",
            ],
            GIT_TIMEOUT_SECONDS,
        )
    except Exception as error:
        logger.warning(
            "review commit log failed repo=%s range=%s error=%s",
            local_path, f"origin/{destination}...{commit}", error,
        )
        return ""
    records = [record.strip() for record in output.split("\x1e")]
    return "\n\n".join(record for record in records if record)


# ── processes ─────────────────────────────────────────────────────


async def _git(local_path: Path, args: list[str], timeout: int) -> str:
    process = await asyncio.create_subprocess_exec(
        "git", "-C", str(local_path), *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await _communicate(process, timeout)
    text = stdout.decode(errors="replace")
    if process.returncode != 0:
        detail = _tail_text(stderr) or _tail_text(stdout) or "no output"
        raise ReviewError(f"git {args[0]} failed ({process.returncode}): {detail}")
    return text


def build_claude_argv(binary: str, model: str, effort: str) -> list[str]:
    """The `claude` command line for one review. Pure, so it can be asserted.

    The prompt is not an argument: it goes in on stdin (`-p` reads it there),
    which keeps it out of `ps` and clear of the variadic tool flags. The reviewer
    rules ride along as an appended system prompt.
    """
    return [
        binary, "-p",
        "--model", model,
        "--effort", effort,
        "--output-format", "stream-json", "--verbose",
        "--tools", ",".join(CLAUDE_TOOLS),
        "--permission-mode", "dontAsk",
        f"--allowedTools={','.join(CLAUDE_ALLOWED_TOOLS)}",
        f"--disallowedTools={','.join(CLAUDE_DISALLOWED_TOOLS)}",
        "--append-system-prompt", REVIEWER_RULES,
        "--strict-mcp-config",
        "--setting-sources", "project",
        "--settings", CLAUDE_SETTINGS,
        "--no-session-persistence",
    ]


async def _run_agent(worktree: Path, prompt: str, timeout: int) -> tuple[int, str, str]:
    assert _config is not None
    runner = _config.review.runner
    # `_run_job` records the resolved `<model>#<effort>` on the live status.
    stored = (running_review or {}).get("model") or _config.review.model
    stdin_data: bytes | None = None
    if runner == "claude":
        binary = _runner_binary("claude")
        name, _, effort = stored.partition("#")
        argv = build_claude_argv(
            binary, name, effort if effort in EFFORTS else "medium"
        )
        stdin_data = prompt.encode()
    else:
        binary = _runner_binary("opencode")
        argv = [
            binary, "run", "--agent", "reviewer", "-m", stored,
            "--format", "json", prompt,
        ]
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(worktree),
        env=_agent_environment(),
        stdin=asyncio.subprocess.PIPE if stdin_data is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    stdout, stderr = await _communicate(process, timeout, group=True, input_data=stdin_data)
    return (
        process.returncode if process.returncode is not None else -1,
        stdout.decode(errors="replace"),
        stderr.decode(errors="replace"),
    )


async def _communicate(
    process: asyncio.subprocess.Process,
    timeout: int,
    *,
    group: bool = False,
    input_data: bytes | None = None,
) -> tuple[bytes, bytes]:
    try:
        return await asyncio.wait_for(process.communicate(input_data), timeout)
    except asyncio.TimeoutError:
        await _terminate(process, group=group)
        raise ReviewTimeout(f"timeout after {timeout}s")
    except asyncio.CancelledError:
        await _terminate(process, group=group)
        raise


async def _terminate(process: asyncio.subprocess.Process, *, group: bool) -> None:
    """SIGTERM the process (or its group), then SIGKILL after the grace period."""
    if process.returncode is not None:
        return
    _signal(process, signal.SIGTERM, group)
    try:
        await asyncio.wait_for(process.wait(), KILL_GRACE_SECONDS)
    except asyncio.TimeoutError:
        _signal(process, signal.SIGKILL, group)
        await process.wait()


def _signal(process: asyncio.subprocess.Process, number: int, group: bool) -> None:
    try:
        if group:
            os.killpg(os.getpgid(process.pid), number)
        else:
            process.send_signal(number)
    except (ProcessLookupError, PermissionError):
        pass


def _runner_binary(runner: str) -> str:
    """The runner's executable, or a ReviewError naming what is missing."""
    if runner == "claude":
        candidate = Path.home() / ".local" / "bin" / "claude"
        found = str(candidate) if candidate.is_file() else shutil.which("claude")
    else:
        candidate = Path.home() / ".opencode" / "bin" / "opencode"
        found = str(candidate) if candidate.is_file() else shutil.which("opencode")
    if found is None:
        raise ReviewError(f"{runner} binary not found")
    return found


def _agent_environment() -> dict[str, str]:
    """The parent environment without secrets, with claude/opencode/node on PATH."""
    environment = {
        key: value
        for key, value in os.environ.items()
        if key != "BITBUCKET_TOKEN" and not key.startswith("ARGUS_")
    }
    path_parts = [
        str(Path.home() / ".local" / "bin"),
        str(Path.home() / ".opencode" / "bin"),
    ]
    path_parts.extend(
        str(path)
        for path in sorted(
            Path.home().glob(".nvm/versions/node/*/bin"), reverse=True
        )
    )
    existing = environment.get("PATH", "")
    if existing:
        path_parts.append(existing)
    environment["PATH"] = os.pathsep.join(path_parts)
    return environment


async def _cleanup_worktree(
    local_path: Path, worktree: Path, run_dir: Path, added: bool
) -> None:
    """Remove the detached worktree and its scratch directory, whatever happened."""
    if added:
        try:
            await _git(
                local_path,
                ["worktree", "remove", "--force", str(worktree)],
                GIT_TIMEOUT_SECONDS,
            )
        except Exception as error:
            logger.warning(
                "review worktree remove failed path=%s error=%s", worktree, error
            )
    shutil.rmtree(run_dir, ignore_errors=True)


# ── helpers ───────────────────────────────────────────────────────


def _cap_result(text: str) -> str:
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return (
        text[:MAX_RESULT_CHARS]
        + f"\n\n[result truncated by Argus at {MAX_RESULT_CHARS} characters]"
    )


def _tail_text(data: bytes | str) -> str:
    text = data.decode(errors="replace") if isinstance(data, bytes) else data
    return text.strip()[-TAIL_CHARS:].strip()
