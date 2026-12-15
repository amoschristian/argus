"""The self-review runner: one review at a time, driven by the reviewer agent.

The API enqueues a review row; one worker task drains the queue. A run is five
stages, each recorded on the row so `/api/status` and the board can say where it
is:

  fetch     update the clone's remote refs for the destination and source
            branch (for a local branch only the base is fetched). Never checks
            anything out in the user's working tree.
  worktree  add a detached worktree at the reviewed commit under /tmp, so the
            review sees exactly that commit and nothing else.
  agent     run `opencode run --agent reviewer` inside it, read-only.
  parse     pull the JSON block out of the agent's prose into the columns.
  cleanup   remove the worktree and the run directory. The terminal row is
            written after this, so a finished run is never reported while its
            scratch directory is still on disk.

The run's exact cost and token counts are read from the agent's step-finish
events (`parser.extract_usage`) and written with the terminal row, so cost is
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
from .config import Config, Repo
from .db import Database, Review
from .prompt import PROMPT_VERSION, build_prompt

logger = logging.getLogger(__name__)

REVIEW_TMP_ROOT = Path("/tmp/opencode/argus-reviews")
FETCH_TIMEOUT_SECONDS = 180
GIT_TIMEOUT_SECONDS = 120
KILL_GRACE_SECONDS = 10
MAX_RESULT_CHARS = 200_000
MAX_ERROR_CHARS = 1000
TAIL_CHARS = 500
REF_RE = re.compile(r"^\S+$")


class ReviewError(Exception):
    """A run that cannot produce a review. Expected, logged as WARNING."""


class ReviewTimeout(ReviewError):
    """A subprocess exceeded its budget and was killed."""


class ReviewConflict(Exception):
    """A review of this commit is already queued or running."""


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


def enqueue(repo: str, pr_id: int, source_commit: str, force: bool) -> tuple[Review, bool]:
    """Queue a PR review or reuse a finished one. True when a row was created."""
    if _database is None or _config is None or _queue is None:
        raise RuntimeError("review runner is not started")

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
        model=_config.review.model,
        prompt_version=PROMPT_VERSION,
    )
    _queue.put_nowait(review.id)
    logger.info(
        "review queued review=%s repo=%s pr=%s commit=%s run=%s",
        review.id, repo, pr_id, source_commit, review.run_no,
    )
    return review, True


def enqueue_local(
    repo: str, branch: str, base_branch: str, source_commit: str, force: bool
) -> tuple[Review, bool]:
    """Queue a local branch review or reuse a finished one. True when created."""
    if _database is None or _config is None or _queue is None:
        raise RuntimeError("review runner is not started")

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
        model=_config.review.model,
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
        usage_columns = _usage_columns(parser.extract_usage(stdout))
        text = parser.extract_text(stdout)
        if returncode != 0 and not text.strip():
            raise ReviewError(
                f"opencode exited {returncode}: {_tail_text(stderr or stdout)}"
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


async def _run_agent(worktree: Path, prompt: str, timeout: int) -> tuple[int, str, str]:
    assert _config is not None
    binary = _opencode_binary()
    if binary is None:
        raise ReviewError("opencode binary not found")
    process = await asyncio.create_subprocess_exec(
        binary, "run", "--agent", "reviewer", "-m", _config.review.model,
        "--format", "json", prompt,
        cwd=str(worktree),
        env=_agent_environment(),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    stdout, stderr = await _communicate(process, timeout, group=True)
    return (
        process.returncode if process.returncode is not None else -1,
        stdout.decode(errors="replace"),
        stderr.decode(errors="replace"),
    )


async def _communicate(
    process: asyncio.subprocess.Process, timeout: int, *, group: bool = False
) -> tuple[bytes, bytes]:
    try:
        return await asyncio.wait_for(process.communicate(), timeout)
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


def _opencode_binary() -> str | None:
    candidate = Path.home() / ".opencode" / "bin" / "opencode"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("opencode")


def _agent_environment() -> dict[str, str]:
    """The parent environment without secrets, with node/opencode on PATH."""
    environment = {
        key: value
        for key, value in os.environ.items()
        if key != "BITBUCKET_TOKEN" and not key.startswith("ARGUS_")
    }
    path_parts = [str(Path.home() / ".opencode" / "bin")]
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
