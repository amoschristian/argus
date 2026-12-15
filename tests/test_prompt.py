"""The server prompt, without a model, a network or a database."""

import unittest

from argus.prompt import COMMITS_LIMIT, PROMPT_VERSION, build_prompt


def prompt(**overrides) -> str:
    args = {
        "repo": "theomarshal/yuvohub",
        "pr_id": 12059,
        "title": "PAYROLL-7001: skip rest days in OT planning",
        "url": "https://bitbucket.org/theomarshal/yuvohub/pull-requests/12059",
        "author": "author",
        "source_branch": "feature/PAYROLL-7001",
        "destination_branch": "release",
        "source_commit": "316c47d1eed7",
        "description": "Only normal working days are affected.",
        "changed_files": ["apps/payroll/my/calculators/overtime.py"],
        "commit_messages": "PAYROLL-7001: skip rest days\nOnly normal working days are affected.",
    }
    args.update(overrides)
    return build_prompt(**args)


def local_prompt(**overrides) -> str:
    args = {
        "repo": "theomarshal/yuvohub",
        "pr_id": None,
        "target_kind": "local",
        "title": "feature/PAYROLL-7001",
        "url": "",
        "author": "",
        "source_branch": "feature/PAYROLL-7001",
        "destination_branch": "uat",
        "source_commit": "316c47d1eed7",
        "description": "",
        "changed_files": ["apps/payroll/my/calculators/overtime.py"],
        "commit_messages": "PAYROLL-7001: skip rest days",
    }
    args.update(overrides)
    return build_prompt(**args)


class PromptVersionTest(unittest.TestCase):
    def test_version_is_seven(self):
        self.assertEqual(PROMPT_VERSION, 7)

    def test_starts_with_self_review_mention(self):
        self.assertTrue(prompt().startswith("@self-review\n"))
        self.assertTrue(local_prompt().startswith("@self-review\n"))

    def test_forbids_running_tests(self):
        self.assertIn("Do not run tests", prompt())
        self.assertIn("Do not run tests", local_prompt())


class LocalPromptTest(unittest.TestCase):
    def test_local_prompt_says_local_branch_not_pull_request(self):
        text = local_prompt()
        self.assertIn("Review the local branch below", text)
        self.assertIn("## Local branch", text)
        self.assertNotIn("## Pull request", text)
        self.assertNotIn("## Description", text)
        self.assertNotIn("PR: #", text)
        self.assertNotIn("URL:", text)
        self.assertNotIn("Author:", text)
        self.assertNotIn("pull-requests/", text)

    def test_local_header_has_repo_branch_base_commit_and_ticket(self):
        text = local_prompt()
        header = text.split("## Local branch", 1)[1].split("## Commits", 1)[0]
        self.assertIn("Repository: theomarshal/yuvohub", header)
        self.assertIn("Branch: feature/PAYROLL-7001 → uat", header)
        self.assertIn("Commit: 316c47d1eed7", header)
        self.assertIn("Ticket: PAYROLL-7001", header)

    def test_local_context_excludes_uncommitted_changes(self):
        text = " ".join(local_prompt().split())
        self.assertIn("This is a local branch review, not a pull request", text)
        self.assertIn("checked out at commit 316c47d1eed7", text)
        self.assertIn("origin/uat has already been fetched", text)
        self.assertIn("uncommitted working-tree changes are NOT part of this review", text)

    def test_local_keeps_commits_files_and_metadata_rules(self):
        text = local_prompt()
        self.assertIn("## Commits", text)
        self.assertIn("PAYROLL-7001: skip rest days", text)
        self.assertIn("## Changed files (1)", text)
        self.assertIn("apps/payroll/my/calculators/overtime.py", text)
        self.assertIn("Do not edit, write, create, delete, or fix any file", text)
        self.assertIn("Do not run git fetch, git checkout, or switch branches", text)
        block = text.split("```json", 1)[1].split("```", 1)[0]
        self.assertIn('"risk_reason"', block)
        self.assertIn('"ticket_gaps"', block)
        self.assertNotIn('"findings"', block)


class CommitsSectionTest(unittest.TestCase):
    def test_commits_appear_after_description(self):
        text = prompt()
        commits_at = text.index("## Commits")
        self.assertGreater(commits_at, text.index("## Description"))
        self.assertLess(commits_at, text.index("## Changed files"))
        self.assertIn("PAYROLL-7001: skip rest days", text)
        self.assertIn("Only normal working days are affected.", text[commits_at:])

    def test_long_commits_are_truncated_with_note(self):
        text = prompt(commit_messages="commit body\n" * 800)
        self.assertIn(
            f"(commit messages truncated at {COMMITS_LIMIT} characters)", text
        )
        section = text.split("## Commits", 1)[1].split("## Changed files", 1)[0]
        self.assertLess(len(section), COMMITS_LIMIT + 200)

    def test_empty_commits_say_none(self):
        section = prompt(commit_messages="").split("## Commits", 1)[1]
        section = section.split("## Changed files", 1)[0]
        self.assertIn("(none)", section)


class TicketSectionTest(unittest.TestCase):
    def test_ticket_instruction_names_key_and_fallback(self):
        text = prompt()
        section = text.split("## Ticket", 1)[1].split("## Tracing", 1)[0]
        self.assertIn("PAYROLL-7001", section)
        self.assertIn("no ticket checked", section)
        self.assertIn("read-only", section)


class TracingSectionTest(unittest.TestCase):
    def test_tracing_checks_generic_classes(self):
        section = prompt().split("## Tracing before you report", 1)[1]
        section = section.split("## Output", 1)[0]
        for term in (
            "callers",
            "approve, cancel, delete, recalculate",
            "stale",
            "overlap versus min/max",
            "timedelta(0)",
            "leaf node",
            "weekend",
        ):
            self.assertIn(term, section)

    def test_tracing_names_no_pull_request_file(self):
        text = prompt()
        section = text.split("## Tracing before you report", 1)[1]
        section = section.split("## Output", 1)[0]
        self.assertNotIn("overtime.py", section)


class MetadataBlockTest(unittest.TestCase):
    def test_schema_is_metadata_only(self):
        text = prompt()
        block = text.split("```json", 1)[1].split("```", 1)[0]
        self.assertIn('"risk_reason"', block)
        self.assertIn('"ticket_gaps"', block)
        self.assertNotIn('"findings"', block)

    def test_read_only_overrides_stay(self):
        text = prompt()
        self.assertIn("Do not edit, write, create, delete, or fix any file", text)
        self.assertIn("Do not run git fetch, git checkout, or switch branches", text)


class OutputStyleTest(unittest.TestCase):
    def test_asks_for_stepwise_sentences(self):
        text = prompt()
        self.assertIn("one causal step per sentence", text)
        self.assertIn("25 words", text)

    def test_asks_for_plain_english_before_symbols(self):
        text = " ".join(prompt().split())
        self.assertIn("plain English", text)
        self.assertIn('refer back to it as "that branch", "the check" or "it"', text)
        self.assertIn("Avoid:", text)
        self.assertIn("Prefer:", text)

    def test_prefer_example_keeps_the_identifier_and_paths(self):
        example = prompt().split("    Prefer:", 1)[1].split("\n", 1)[0]
        self.assertIn("`get_working_hours_of_a_day('saturday')`", example)
        self.assertIn("`apps/leave/models.py:3023`", example)
        self.assertIn("`apps/timesheet/service/calculator.py:494-495`", example)
        self.assertIn("`calculate_time_synced`", example)

    def test_example_models_the_structured_skeleton(self):
        text = prompt()
        self.assertNotIn("steps → what goes wrong", text)
        example = text.split("on its own lines:", 1)[1].split("Every finding", 1)[0]
        for line in (
            "    [Critical] apps/timesheet/service/calculator.py:27-34 — short one-line title",
            "    Summary: The request-based split pays rest-day overtime as regular time",
            "    When does it happen:",
            "    - The company runs `overtime_based_on_request` and works a rest day",
            "    Root cause:",
            "    1. `split_timesheet_based_on_request` asks for that rest day's working",
            "    Impact:",
            "    - The approved rest-day overtime is paid as regular time",
            "    Technical evidence: the full stepwise narrative",
            "    Fix: gate `split_timesheet_based_on_request` on",
        ):
            self.assertIn(line, example)
        self.assertNotIn("→", example)

    def test_example_root_cause_steps_carry_inline_refs(self):
        example = prompt().split("    Root cause:", 1)[1].split("    Impact:", 1)[0]
        self.assertIn("`split_timesheet_based_on_request`", example)
        self.assertIn("`calculate_time_synced`", example)
        self.assertIn("`apps/timesheet/service/calculator.py:27-34`", example)
        self.assertIn("`apps/timesheet/service/calculator.py:494-495`", example)

    def test_fix_guidance_asks_for_two_sentences(self):
        text = prompt().split("## Output", 1)[1]
        self.assertIn(
            "one short imperative sentence for the change, then a separate"
            " sentence for the test to add",
            text.replace("\n", " "),
        )


class StructuredSectionsTest(unittest.TestCase):
    def test_names_every_section(self):
        text = prompt()
        for label in (
            "Summary:",
            "When does it happen:",
            "Root cause:",
            "Impact:",
            "Technical evidence:",
        ):
            self.assertIn(label, text)

    def test_points_are_complete_explanatory_sentences(self):
        text = " ".join(prompt().split())
        self.assertIn("is a complete short sentence", text)
        self.assertIn("15-30 words", text)
        self.assertIn("Never a `flag=True` fragment", text)
        self.assertIn('Never a noun phrase like "Lost pay"', text)

    def test_technical_evidence_is_mandatory_and_supports_the_sections(self):
        text = " ".join(prompt().split())
        self.assertIn("Technical evidence is mandatory", text)
        self.assertIn("must be supported in Technical evidence", text)
        self.assertIn("Do not treat a claim as covered just because a bullet", text)

    def test_lists_are_required_but_evidence_and_fix_stay_prose(self):
        text = " ".join(prompt().split())
        self.assertIn("bulletize the Technical evidence or Fix text", text)
        self.assertIn("are required lists; the evidence and the Fix stay prose", text)
        self.assertIn("the sections explain what is happening and why", text)

    def test_every_section_keeps_the_plain_english_rules(self):
        text = " ".join(prompt().split())
        self.assertIn("Write every section in plain English", text)
        self.assertIn("No file:line and no symbol chain in it", text)
        self.assertIn("one condition per bullet", text)
        self.assertIn("one consequence per bullet", text)
        self.assertIn("one causal step per point in causal order", text)


class CompletenessTest(unittest.TestCase):
    """v5 must not repeat v4's dropped-evidence failure mode."""

    def test_completeness_outranks_plain_english(self):
        text = " ".join(prompt().split())
        self.assertIn("Completeness outranks brevity and plain English", text)
        self.assertIn(
            "never a reason to omit it", text
        )
        self.assertIn("must appear exactly once in Technical evidence", text)
        self.assertIn("If a reader cannot find the code", text)

    def test_evidence_names_every_distinct_location(self):
        text = " ".join(prompt().split())
        self.assertIn("every distinct location", text)
        self.assertIn("and every function or value the chain depends on", text)
        self.assertIn("it is collapsed by default", text)
        self.assertIn("does not license dropping it from the finding", text)

    def test_naming_rules_are_scoped_by_layer(self):
        text = " ".join(prompt().split())
        self.assertIn("The naming rules depend on the layer", text)
        self.assertIn("Root cause is the debugging layer", text)
        self.assertIn("Technical evidence is the forensic layer", text)


class InlineReferenceTest(unittest.TestCase):
    """v6 puts the location in the Root cause sentence, not only the evidence."""

    def test_root_cause_step_names_function_and_path(self):
        text = " ".join(prompt().split())
        self.assertIn(
            "must name the exact function and its path:lines in that sentence",
            text,
        )
        self.assertIn("in backticks", text)

    def test_root_cause_forbids_invented_lines(self):
        text = " ".join(prompt().split())
        self.assertIn("never guess a line number", text)
        self.assertIn("cite only locations you actually read or traced", text)

    def test_fix_names_the_function_or_condition(self):
        text = " ".join(prompt().split())
        self.assertIn("name the exact function or condition", text)
        self.assertIn("`split_timesheet_based_on_request`", text)

    def test_when_names_the_exact_setting(self):
        text = " ".join(prompt().split())
        self.assertIn("names that exact setting once in backticks", text)
        self.assertIn("`overtime_based_on_request`", text)


if __name__ == "__main__":
    unittest.main()
