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


class PromptVersionTest(unittest.TestCase):
    def test_version_is_three(self):
        self.assertEqual(PROMPT_VERSION, 3)

    def test_starts_with_self_review_mention(self):
        self.assertTrue(prompt().startswith("@self-review\n"))

    def test_forbids_running_tests(self):
        self.assertIn("Do not run tests", prompt())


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


if __name__ == "__main__":
    unittest.main()
