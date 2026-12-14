"""The prompt Argus hands the reviewer agent, built from one pull request.

The reviewer runs headless in a detached worktree, so the prompt has to carry
every fact the agent would otherwise fetch — and has to forbid the fetching,
because a read-only review must not touch the user's clone or fix code it finds.

The prompt starts with the skill mention `@self-review`; that is how OpenCode
loads the repository's self-review skill by ID. Argus parses findings from the
prose report verbatim (v2), so the report must stay in the skill's exact format
and the JSON block carries metadata only. Before v2 the block also held a
`findings` array, whose copy was compressed and lost file:line references.

v3 adds the context the reviewer could not derive from the diff alone — the
commit messages, permission to read the ticket, and a tracing checklist — so
findings follow a change into its callers instead of stopping at the diff.
"""

import re

PROMPT_VERSION = 3
DESCRIPTION_LIMIT = 4000
COMMITS_LIMIT = 6000
FILES_LIMIT = 200

TICKET_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")


def ticket_key(*candidates: str) -> str:
    """The first Jira key in the title or branch, or "unknown"."""
    for candidate in candidates:
        match = TICKET_RE.search(candidate or "")
        if match:
            return match.group(1)
    return "unknown"


def build_prompt(
    *,
    repo: str,
    pr_id: int,
    title: str,
    url: str,
    author: str,
    source_branch: str,
    destination_branch: str,
    source_commit: str,
    description: str,
    changed_files: list[str],
    commit_messages: str = "",
) -> str:
    """The exact server prompt for one review."""
    ticket = ticket_key(title, source_branch)

    body = (description or "").strip()
    description_note = ""
    if len(body) > DESCRIPTION_LIMIT:
        body = body[:DESCRIPTION_LIMIT]
        description_note = f"\n(description truncated at {DESCRIPTION_LIMIT} characters)"
    if not body:
        body = "(empty)"

    commits = (commit_messages or "").strip()
    commits_note = ""
    if len(commits) > COMMITS_LIMIT:
        commits = commits[:COMMITS_LIMIT]
        commits_note = f"\n(commit messages truncated at {COMMITS_LIMIT} characters)"
    if not commits:
        commits = "(none)"

    files = list(changed_files)
    omitted = max(0, len(files) - FILES_LIMIT)
    listed = files[:FILES_LIMIT]
    file_lines = "\n".join(f"- {path}" for path in listed)
    if omitted:
        file_lines += f"\n- ... +{omitted} more"

    return f"""@self-review

Review the pull request below and report as the self-review skill says. This is
a read-only review: report findings, do not change anything.

## Pull request
- Repository: {repo}
- PR: #{pr_id} — {title}
- URL: {url or "(unknown)"}
- Author: {author or "(unknown)"}
- Branch: {source_branch} → {destination_branch}
- Commit: {source_commit}
- Ticket: {ticket}

## Description
{body}{description_note}

## Commits
{commits}{commits_note}

## Changed files ({len(files)})
{file_lines or "- (none)"}

## Context — already done for you, do not repeat it
- The worktree is already checked out at commit {source_commit}, and
  origin/{destination_branch} has already been fetched.
- Do not run git fetch, git checkout, or switch branches.
- Do not edit, write, create, delete, or fix any file. Report only; the author
  applies the fixes.
- Do not run tests. If something can only be confirmed by running them, say so
  under not_verified.

## Ticket
Fetch the Jira ticket {ticket} using the Atlassian/Jira tools available in this
session, if any. Quote its acceptance criteria / UAC scenarios when judging
ticket coverage. If Jira tools are unavailable or the fetch fails, proceed
without it and state 'no ticket checked' under Not verified. Reading the ticket
is read-only and does not violate the no-edit rule above.

## Tracing before you report
A finding that stops at the changed lines is shallow. Before finalizing, trace
every changed function to its callers and to the lifecycle entry points that
reach it — save, approve, cancel, delete, recalculate, and any batch or cron
path — and follow the data one step past the change. Then check these classes
wherever they apply:

- Replaced or split records: where the change replaces, supersedes or splits a
  record, verify what happens to the child, split or dependent rows the old
  path created or left behind — updated, orphaned, or double-counted.
- Combined periods or amounts: where the change combines periods, amounts or
  sets of rows, verify the intended semantics — overlap versus min/max, sum
  versus a single value — against how callers actually supply them.
- Zero and empty values: where a value can be zero, empty, None, or a zero
  duration such as timedelta(0) whose truthiness differs from the intended
  test, verify the branch compares by value rather than by truthiness.
- Propagation on re-save: where a related record changes after the main row
  already exists, verify the main row is re-saved or recomputed rather than
  left stale, and that its existing values are not doubled.
- Migrations: where the change adds a migration, verify its leaf node against
  origin/{destination_branch} so it applies cleanly on the destination branch.
- Date-dependent tests: where the change or its tests depend on today, the
  weekend or holidays, verify the outcome on a day where that assumption
  fails.

## Output
Follow the self-review skill's normal report format: the Reviewed: line, one
entry per finding, ticket gaps, and the paste-ready block (Tests:, Self-review:,
Risk:, Ticket:, Not verified:). Report only Security, Critical and Major
findings — nothing below Major.

Argus parses the findings from this prose report, verbatim, so write each
finding exactly as the skill does, one per finding, on its own lines:

    [Critical] apps/timesheet/service/calculator.py:27-34 — short one-line title
    Failure: concrete inputs or steps → what goes wrong. Keep every detail,
    file:line reference and number.
    Fix: the change that resolves it.

Do not shorten, reword, summarize or bulletize the failure and fix text, and do
not repeat any finding in the JSON block. The location is `path:lines` where
lines is `41`, `41,296` or `27-34`; use `process` for a finding that belongs to
no file. Severity is Security, Critical or Major — capitalized exactly.

After the report, append exactly one fenced JSON block and nothing after it.
It carries metadata only. It must match this schema:

```json
{{
  "reviewed_sha": "<the commit you reviewed>",
  "risk": "Low|Medium|High",
  "risk_reason": "<what set the level and what to check in UAT>",
  "uat": ["<short thing to check>"],
  "ticket_gaps": [{{"item": "<ticket line or requirement>", "status": "<covered|partly|missing|unrelated>"}}],
  "tests": "<tests seen failing then passing, or why not testable>",
  "not_verified": "<what could not be checked>"
}}
```

Rules for the block:
- risk is Low, Medium or High — capitalized exactly.
- uat is a list of short strings.
- The block holds no findings. Every finding lives in the prose report above,
  in the format shown; the board reads them from there.
"""
