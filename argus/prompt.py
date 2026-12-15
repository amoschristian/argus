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

v4 changes only how findings are written: short stepwise sentences in plain
English (setup, mechanism, result, impact, contrast) instead of clause-chained,
symbol-first prose, every detail kept but redistributed across sentences. The
parsed format is unchanged; the version bump lets runs be compared by prompt
version.

v5 splits each finding's body into structured sections — Summary, When does it
happen, Root cause, Impact and Technical evidence — followed by the Fix. The
sections are the readable explanation layer above the evidence: every point is
a complete short sentence saying what happens and why it matters. Technical
evidence stays mandatory and carries the full v4 narrative, but v5 makes
completeness outrank plain English there: every distinct path:line, function and
number the chain relies on must appear once in the finding, because a v4-style
naming rule taught the model to drop references instead of rewording them. The
parser reads the labelled sections and falls back to the v4 prose body when the
labels are absent, so reports written before v5 still render. The version bump
lets runs be compared by prompt version.

v6 keeps the v5 sections and story but moves the location into the sentences. A
debugging reader needs the path while reading the Root cause, not only in the
collapsed Technical evidence, so every Root cause step names the exact function
and its path:lines inline, and the Fix names the function or condition it
changes. Summary and Impact stay path-free. The parsed format is unchanged; the
version bump lets runs be compared by prompt version.

v7 adds local branch reviews alongside pull requests. The local prompt says it
is a local branch review (committed branch state only), replaces the Pull
request/Description header with a Local branch header, and explicitly excludes
uncommitted working-tree changes. The read-only rules, tracing checklist, prose
format and JSON metadata schema are unchanged.
"""

import re

PROMPT_VERSION = 7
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
    pr_id: int | None = None,
    title: str,
    url: str = "",
    author: str = "",
    source_branch: str,
    destination_branch: str,
    source_commit: str,
    description: str = "",
    changed_files: list[str],
    commit_messages: str = "",
    target_kind: str = "pr",
) -> str:
    """The exact server prompt for one review."""
    if target_kind not in ("pr", "local"):
        raise ValueError(f"unknown target_kind {target_kind!r}")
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

    if target_kind == "local":
        intro = (
            "Review the local branch below and report as the self-review skill says. This is\n"
            "a read-only review: report findings, do not change anything."
        )
        header = (
            "## Local branch\n"
            f"- Repository: {repo}\n"
            f"- Branch: {source_branch} → {destination_branch}\n"
            f"- Commit: {source_commit}\n"
            f"- Ticket: {ticket}"
        )
        description_section = ""
        context = (
            "## Context — already done for you, do not repeat it\n"
            "- This is a local branch review, not a pull request. The worktree is already\n"
            f"  checked out at commit {source_commit}, and origin/{destination_branch} has "
            "already been fetched.\n"
            "- Only committed branch state is reviewed; uncommitted working-tree changes\n"
            "  are NOT part of this review.\n"
            "- Do not run git fetch, git checkout, or switch branches.\n"
            "- Do not edit, write, create, delete, or fix any file. Report only; the author\n"
            "  applies the fixes.\n"
            "- Do not run tests. If something can only be confirmed by running them, say so\n"
            "  under not_verified."
        )
    else:
        intro = (
            "Review the pull request below and report as the self-review skill says. This is\n"
            "a read-only review: report findings, do not change anything."
        )
        header = (
            "## Pull request\n"
            f"- Repository: {repo}\n"
            f"- PR: #{pr_id} — {title}\n"
            f"- URL: {url or '(unknown)'}\n"
            f"- Author: {author or '(unknown)'}\n"
            f"- Branch: {source_branch} → {destination_branch}\n"
            f"- Commit: {source_commit}\n"
            f"- Ticket: {ticket}"
        )
        description_section = f"## Description\n{body}{description_note}\n\n"
        context = (
            "## Context — already done for you, do not repeat it\n"
            f"- The worktree is already checked out at commit {source_commit}, and\n"
            f"  origin/{destination_branch} has already been fetched.\n"
            "- Do not run git fetch, git checkout, or switch branches.\n"
            "- Do not edit, write, create, delete, or fix any file. Report only; the author\n"
            "  applies the fixes.\n"
            "- Do not run tests. If something can only be confirmed by running them, say so\n"
            "  under not_verified."
        )

    return f"""@self-review

{intro}

{header}

{description_section}## Commits
{commits}{commits_note}

## Changed files ({len(files)})
{file_lines or "- (none)"}

{context}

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
    Summary: The request-based split pays rest-day overtime as regular time, so
    the employee loses the approved overtime pay.
    When does it happen:
    - The company runs `overtime_based_on_request` and works a rest day, which
      the working-hours lookup treats as non-working.
    Root cause:
    1. `split_timesheet_based_on_request` asks for that rest day's working
       hours and gets zero, so it never sets the overtime duration
       (`apps/timesheet/service/calculator.py:27-34`).
    2. `calculate_time_synced` returns zero as well
       (`apps/timesheet/service/calculator.py:494-495`), so the pay item
       recommendation is left as None.
    Impact:
    - The approved rest-day overtime is paid as regular time, so the employee
      is underpaid for the hours worked.
    - The payslip shows no overtime line, so payroll cannot see the overtime
      was dropped.
    Technical evidence: the full stepwise narrative — execution flow, every
    distinct location and function, the numbers and the contrasting case.
    Fix: gate `split_timesheet_based_on_request` on
    `day_type == Timesheet.DayType.WORK` so a rest day keeps its overtime, then
    add a rest-day test.

Every finding carries all five sections in that order — Summary, When does it
happen, Root cause, Impact and Technical evidence — and then the Fix. Never
drop one. A scenario with a single trigger still gets that scenario written as
the one bullet under When does it happen.

Every bullet and numbered point is a complete short sentence, not a clipped
keyword fragment. Aim for roughly 15-30 words per point and always say what
happens and why it matters: the condition and what it triggers, the step and
what it causes, the consequence and who it hits. "Overtime is lost" is too
thin; "The approved overtime is paid as regular time, so the employee is
underpaid for the hours worked" explains it.

The sections are the readable explanation layer above the Technical evidence,
not a replacement for it. Technical evidence is mandatory, is the deepest
layer, and carries the full detail. Every claim in Summary, When does it
happen, Root cause and Impact must be supported in Technical evidence, with
the file:line reference and the number that prove it. Do not treat a claim as
covered just because a bullet mentions it: the evidence has to show the
working. Do not repeat the same sentences across sections — the sections
explain what is happening and why, the evidence shows the working.

- Summary: two or three short sentences, at most about 45 words. Give the
  overview: what is happening, why it happens, and who or what it affects. No
  file:line and no symbol chain in it.
- When does it happen: bullets only, one condition per bullet, written as a
  full sentence — "The company has request-based overtime on and overtime on
  rest days is also enabled." Never a `flag=True` fragment. A condition that is
  a setting or flag names that exact setting once in backticks inside the
  sentence, for example `overtime_based_on_request`.
- Root cause: numbered points, one causal step per point in causal order, one
  or two sentences each. Explain the mechanism and its link to the next step
  ("..., because ..." or "..., so ..."). Each step must name the exact
  function and its path:lines in that sentence, in backticks — a debugging
  reader needs the location while reading the step, not only in the collapsed
  evidence. A step whose mechanism is a guard, branch or reset in the header
  file cites that file:lines for the step. Keep the complete explanatory
  sentence: the 15-30 word aim can bend slightly when the references are
  included, intelligibility first. Also never guess a line number: cite only
  locations you actually read or traced in the code, and if a step's location
  is the header location, still spell it in the step sentence.
- Impact: bullets only, one consequence per bullet, written as a full sentence
  that says who loses or gets what and why in one clause. Never a noun phrase
  like "Lost pay".
- Technical evidence: prose paragraphs, the deepest layer: the full stepwise
  narrative with execution flow, every distinct location beyond the header's
  own, every function and value the chain relies on, the numbers, and the
  contrasting case. Moving detail into Technical evidence does not license
  dropping it from the finding entirely — if a location or value is not here,
  it is not anywhere.
- Fix: prose, not bullets — the change that resolves it, then the test to add.
  The Fix must name the exact function or condition being changed once in
  backticks, for example gating `split_timesheet_based_on_request` on
  `day_type == Timesheet.DayType.WORK`, and keep the imperative sentence and
  the test sentence as prose.

Completeness outranks brevity and plain English: plain wording is for how a
detail is phrased, never a reason to omit it. Every function, flag value, line
number and distinct location the causal chain relies on must appear exactly
once in Technical evidence. A location cited in a Root cause step is repeated
there once, by design: the step reads well and the evidence still shows the
working. If a reader cannot find the code from the finding alone, evidence was
dropped.

Write every section in plain English, the way a human programmer explains the
problem: short sentences, one causal step per sentence, in order — the setup
(flags and inputs), what the code then does, the result, the impact, then any
contrasting case. Aim for at most about 25 words per sentence, and do not chain
clauses with semicolons or arrows. Let the company, employee, timesheet,
branch or check doing something be the subject, not a code symbol. Use
backticks only where spelling matters, not for True, 0, 8h or concepts like
rest day.

The naming rules depend on the layer. Summary and Impact are the readable
layer: keep file:line detail out of them, no symbol chain in Summary, and refer
to code in plain words. When does it happen keeps its full condition sentences,
but a condition that is a setting or flag names that exact setting once in
backticks inside the sentence, for example `overtime_based_on_request`. Root
cause is the debugging layer: each numbered step must name the exact function
and its path:lines in that sentence, in backticks — the reader is tracing the
bug, so the location belongs in the step itself. Technical evidence is the
forensic layer: it must name, exactly and once in the evidence, every distinct
location (path:lines) beyond the header's own, and every function or value the
chain depends on — the guard, the calculation, its callers and any other
supporting location — because it is collapsed by default, so anything not there
is effectively lost to a reader. After a name has appeared, refer back to it as
"that branch", "the check" or "it".

    Avoid: `get_hours('saturday')` returns 0 (apps/leave/models.py:3023), so `overtime` is reset, and `calculate_time_synced` returns 0 at calculator.py:494.
    Prefer: For a rest day, `get_working_hours_of_a_day('saturday')` returns 0 (`apps/leave/models.py:3023`), so the separator's positive-hours guard never fires. `calculate_time_synced` then returns 0 (`apps/timesheet/service/calculator.py:494-495`), and the pay item recommendation is left as None.

Plain English must keep the exact scenario — flags, hours, day type, expected
versus actual — and name the identifier once where a reader needs it to find
the code. Keeping every detail matters more than brevity: split a long clause
into its own sentence rather than dropping it. Write the Fix the same way: one
short imperative sentence for the change, then a separate sentence for the test
to add.

Do not shorten, reword, summarize or bulletize the Technical evidence or Fix
text, and do not repeat any finding in the JSON block. The When does it happen
and Impact bullets, and the Root cause steps, are required lists; the evidence
and the Fix stay prose. The location is `path:lines` where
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
