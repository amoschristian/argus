"""Local git helpers for reviewing branches in the configured clones.

Everything here is argument-list subprocesses (no shell). Branch and base names
are validated before they reach git because they originate in HTTP requests.
"""

import asyncio
import logging
import re
from pathlib import Path
from typing import Iterable

from .config import Repo

logger = logging.getLogger(__name__)

GIT_TIMEOUT_SECONDS = 120
REF_RE = re.compile(r"^\S+$")
FORBIDDEN_REF_CHARS = frozenset(":~^?*[\\")


class LocalError(Exception):
    """A local branch/git operation that could not be completed."""


class InvalidRef(ValueError):
    """A branch or base ref is not a plain, safe git ref."""


class LocalGitError(LocalError):
    """A git command failed."""


class BranchNotFound(LocalGitError):
    """The requested branch does not exist under refs/heads."""


def validate_ref(value: str, label: str = "ref") -> str:
    """Reject anything that is not a plain, safe git branch ref.

    Same base rules as reviewer._validate_ref (non-empty, no leading dash, no
    whitespace, no `..`) plus branch-name/refspec restrictions, so a value can
    never become a git option or refspec.
    """
    ref = value or ""
    if (
        not ref
        or ref.startswith("-")
        or ".." in ref
        or not REF_RE.match(ref)
        or any(char in FORBIDDEN_REF_CHARS for char in ref)
        or any(ord(char) < 32 or ord(char) == 127 for char in ref)
        or "@{" in ref
        or ref.startswith("/")
        or ref.endswith("/")
        or "//" in ref
        or ref.endswith(".")
        or ref.endswith(".lock")
    ):
        raise InvalidRef(f"invalid {label} {value!r}")
    for part in ref.split("/"):
        if (
            not part
            or part.startswith(".")
            or part.endswith(".")
            or part.endswith(".lock")
        ):
            raise InvalidRef(f"invalid {label} {value!r}")
    return ref


async def _git(
    local_path: Path,
    args: list[str],
    timeout: int = GIT_TIMEOUT_SECONDS,
) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            "git",
            "-C",
            str(local_path),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as error:
        raise LocalGitError("git binary not found") from error
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise LocalGitError(f"git {args[0]} timed out after {timeout}s")
    except asyncio.CancelledError:
        process.kill()
        await process.wait()
        raise

    text = stdout.decode(errors="replace")
    if process.returncode != 0:
        detail = (
            stderr.decode(errors="replace").strip()
            or stdout.decode(errors="replace").strip()
            or "no output"
        )
        raise LocalGitError(f"git {args[0]} failed ({process.returncode}): {detail[-500:]}")
    return text


async def _current_branch(local_path: Path) -> str:
    try:
        return (
            await _git(
                local_path,
                ["symbolic-ref", "--short", "--quiet", "HEAD"],
                GIT_TIMEOUT_SECONDS,
            )
        ).strip()
    except LocalGitError:
        return ""


async def list_branches(repos: Iterable[Repo]) -> list[dict]:
    """Scan refs/heads in each configured repo independently.

    A missing or unreadable localPath logs a warning and is skipped so one bad
    repository never hides the others' branches.
    """
    branches: list[dict] = []
    for repo in repos:
        path = repo.local_path
        if not str(path) or not path.is_dir():
            logger.warning(
                "local branch scan skipped repo=%s reason=missing local path %s",
                repo.name,
                path,
            )
            continue
        try:
            current = await _current_branch(path)
            output = await _git(
                path,
                [
                    "for-each-ref",
                    "--format=%(refname)%00%(objectname)%00%(committerdate:iso-strict)%00%(subject)",
                    "refs/heads",
                ],
                GIT_TIMEOUT_SECONDS,
            )
        except Exception as error:
            logger.warning(
                "local branch scan failed repo=%s path=%s error=%s",
                repo.name,
                path,
                error,
            )
            continue

        repo_branches: list[dict] = []
        for line in output.splitlines():
            if not line.strip():
                continue
            parts = line.split("\x00")
            if len(parts) < 3:
                continue
            refname, head_commit, updated_on = parts[0], parts[1], parts[2]
            commit_subject = parts[3] if len(parts) > 3 else ""
            prefix = "refs/heads/"
            if not refname.startswith(prefix):
                continue
            branch = refname[len(prefix):]
            if not branch:
                continue
            repo_branches.append(
                {
                    "repo": repo.name,
                    "branch": branch,
                    "head_commit": head_commit,
                    "updated_on": updated_on,
                    "commit_subject": commit_subject,
                    "current": branch == current,
                    "default_base": repo.default_base,
                }
            )
        repo_branches.sort(key=lambda item: item["branch"])
        branches.extend(repo_branches)
    return branches


async def resolve_branch(local_path: Path, branch: str) -> str:
    """Resolve a branch under refs/heads to its commit id."""
    ref = validate_ref(branch, "branch")
    try:
        output = await _git(
            local_path,
            [
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/heads/{ref}^{{commit}}",
            ],
            GIT_TIMEOUT_SECONDS,
        )
    except LocalGitError as error:
        raise BranchNotFound(f"branch {branch!r} not found") from error
    commit = output.strip()
    if not commit:
        raise BranchNotFound(f"branch {branch!r} not found")
    return commit


async def get_branch(repo: Repo, branch: str) -> dict | None:
    """One scanned branch entry, or None when the branch/repo path is gone."""
    branch = validate_ref(branch, "branch")
    if not str(repo.local_path) or not repo.local_path.is_dir():
        return None
    for item in await list_branches([repo]):
        if item["branch"] == branch:
            return item
    return None
