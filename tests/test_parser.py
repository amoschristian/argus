"""Reviewer output parsing, without a model, a network or a database."""

import json
import unittest

from argus.parser import (
    extract_text,
    extract_text_claude,
    extract_usage,
    extract_usage_claude,
    parse_review,
)


MESSY_REVIEW = """Reviewed: 316c47d1eed7, whole branch
Tests: not run — read-only review

## Findings

[Major] apps/payroll/my/calculators/overtime.py:41 — the rate is not pro-rated
Failure: an employee who joins mid-month gets a full month of overtime pay.
Fix: pro-rate by the days employed.

[Major] apps/payroll/my/views/release.py:296 — release re-reads every payslip
Failure: releasing a 3000-employee payroll loads all payslips at once.
Fix: iterate the queryset in batches.

[Major] apps/payroll/my/services/payrun.py:88 — recall ignores the lock
Failure: a recall during release double-counts a pay item.
Fix: take the advisory lock before recalling.

[Major] apps/payroll/my/models/payrunitem.py:12 — deleted rows stay in totals
Failure: a soft-deleted pay item keeps contributing to gross pay.
Fix: filter deleted rows from the totals query.

[Major] apps/payroll/my/tests/test_release.py:1 — behaviour change untested
Failure: the new release path has no regression test.
Fix: add a test for release and recall on one pay run.

[Major] process — the branch mixes two tickets
Failure: PRODUCT-6010 and PRODUCT-6999 changes are in one branch.
Fix: split the unrelated change out.

Ticket gaps:
- PRODUCT-6010 says "approve, release and recall" — recall is only partly done.

```json
{
  "reviewed_sha": "316c47d1eed7",
  "risk": "High",
  "risk_reason": "Payroll release and recall maths",
  "uat": [
    "Release and recall a mid-month payroll",
    "Check a soft-deleted pay item is excluded from gross pay"
  ],
  "findings": [
    {"severity": "Major", "file": "apps/payroll/my/views/release.py", "lines": "296", "title": "release re-reads every payslip", "failure": "Releasing a 3000-employee payroll loads all payslips at once.", "fix": "Iterate in batches."},
    {"severity": "Major", "file": "apps/payroll/my/calculators/overtime.py", "lines": "41,296", "title": "overtime rate not pro-rated", "failure": "An employee who joins mid-month gets a full month of overtime pay.", "fix": "Pro-rate by days employed."},
    {"severity": "Major", "file": null, "lines": null, "title": "branch mixes two tickets", "failure": "PRODUCT-6010 and PRODUCT-6999 changes are in one branch.", "fix": "Split the unrelated change out."},
    {"severity": "Major", "file": "apps/payroll/my/services/payrun.py", "lines": "88", "title": "recall ignores the lock", "failure": "A recall during release double-counts a pay item.", "fix": "Take the advisory lock first."},
    {"severity": "Major", "file": "apps/payroll/my/models/payrunitem.py", "lines": "12", "title": "deleted rows stay in totals", "failure": "A soft-deleted pay item keeps contributing to gross pay.", "fix": "Filter deleted rows."},
    {"severity": "Major", "file": "apps/payroll/my/tests/test_release.py", "lines": "1", "title": "behaviour change untested", "failure": "The new release path has no regression test.", "fix": "Add a release and recall test."}
  ],
  "ticket_gaps": [{"item": "PRODUCT-6010: approve, release and recall", "status": "partly"}],
  "tests": "not run — read-only review",
  "not_verified": "No database, so the batch count was reasoned from the queryset."
}
```
"""


class MessyReviewTest(unittest.TestCase):
    def setUp(self):
        self.result = parse_review(MESSY_REVIEW)

    def test_parses(self):
        self.assertTrue(self.result.ok)

    def test_risk_and_effective_risk(self):
        self.assertEqual(self.result.data["risk"], "High")
        self.assertEqual(self.result.data["risk_effective"], "High")

    def test_counts(self):
        findings = self.result.data["findings"]
        self.assertEqual(len(findings), 6)
        self.assertEqual(sum(1 for f in findings if f["severity"] == "Major"), 6)

    def test_findings_keep_prose_order_within_a_severity(self):
        findings = self.result.data["findings"]
        # Findings come from the prose, verbatim, in report order (stable sort:
        # all six are Major, so nothing moves). The JSON block is a condensed
        # copy and is no longer what the board stores.
        self.assertEqual(self.result.findings_source, "prose")
        self.assertEqual(
            [finding["file"] for finding in findings],
            [
                "apps/payroll/my/calculators/overtime.py",
                "apps/payroll/my/views/release.py",
                "apps/payroll/my/services/payrun.py",
                "apps/payroll/my/models/payrunitem.py",
                "apps/payroll/my/tests/test_release.py",
                "process",
            ],
        )
        self.assertEqual(findings[0]["lines"], "41")
        self.assertEqual(findings[0]["title"], "the rate is not pro-rated")
        self.assertIsNone(findings[5]["lines"])

    def test_uat_stays_a_list(self):
        self.assertEqual(len(self.result.data["uat"]), 2)
        self.assertTrue(all(isinstance(item, str) for item in self.result.data["uat"]))

    def test_ticket_gaps(self):
        self.assertEqual(
            self.result.data["ticket_gaps"],
            [{"item": "PRODUCT-6010: approve, release and recall", "status": "partly"}],
        )


class CleanReviewTest(unittest.TestCase):
    def test_no_findings_low_risk(self):
        text = "Self-review: no Security, Critical or Major findings\n\n```json\n" + json.dumps(
            {
                "reviewed_sha": "abc123",
                "risk": "Low",
                "risk_reason": "Docs only",
                "uat": [],
                "findings": [],
                "ticket_gaps": [],
                "tests": "not needed",
                "not_verified": "",
            }
        ) + "\n```\n"
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["findings"], [])
        self.assertEqual(result.data["risk"], "Low")
        self.assertEqual(result.data["risk_effective"], "Low")


class BrokenReviewTest(unittest.TestCase):
    def test_missing_json_fails(self):
        result = parse_review("Reviewed: abc123\nNo JSON here, just prose.")
        self.assertFalse(result.ok)
        self.assertIsNone(result.data)

    def test_invalid_json_is_not_repaired(self):
        text = '```json\n{"risk": "High", "findings": [{"severity": "Major",},],}\n```'
        result = parse_review(text)
        self.assertFalse(result.ok)

    def test_empty_text_fails(self):
        self.assertFalse(parse_review("").ok)


class ShapeVarianceTest(unittest.TestCase):
    def test_lowercase_and_semicolon_strings_are_normalized(self):
        text = (
            "```json\n"
            '{"reviewed_sha": "abc", "risk": "high", "risk_reason": "r", '
            '"uat": "check one; check two;", '
            '"findings": [{"severity": "major", "file": "a.py", "lines": 41, '
            '"failure": "It breaks. Repro: run it.", "fix": "Fix it."}], '
            '"ticket_gaps": ["PRODUCT-1: missing bit"], '
            '"tests": "", "not_verified": ""}\n'
            "```"
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        data = result.data
        self.assertEqual(data["risk"], "High")
        self.assertEqual(data["risk_effective"], "High")
        self.assertEqual(data["uat"], ["check one", "check two"])
        finding = data["findings"][0]
        self.assertEqual(finding["severity"], "Major")
        self.assertEqual(finding["lines"], "41")
        self.assertEqual(finding["title"], "It breaks")
        self.assertEqual(data["ticket_gaps"], [{"item": "PRODUCT-1: missing bit", "status": ""}])

    def test_security_finding_forces_high(self):
        text = (
            "```json\n"
            '{"risk": "Medium", "findings": [{"severity": "Security", '
            '"file": "api.py", "lines": "9", "title": "unscoped", '
            '"failure": "any id", "fix": "scope it"}]}\n'
            "```"
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["risk"], "Medium")
        self.assertEqual(result.data["risk_effective"], "High")

    def test_unknown_severity_is_kept_verbatim(self):
        text = (
            '```json\n{"risk": "Low", "findings": [{"severity": "Minor", '
            '"title": "t", "failure": "f", "fix": "x"}]}\n```'
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["findings"][0]["severity"], "Minor")
        self.assertEqual(result.data["risk_effective"], "Low")


class TwoBlocksTest(unittest.TestCase):
    def test_last_parseable_block_wins(self):
        first = '```json\n{"risk": "Low", "findings": []}\n```'
        second = (
            '```json\n{"risk": "High", "findings": [{"severity": "Critical", '
            '"file": "money.py", "lines": "1", "title": "wrong tax", '
            '"failure": "tax is wrong", "fix": "fix tax"}]}\n```'
        )
        text = f"{first}\nSome prose in between.\n{second}"
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["risk"], "High")
        self.assertEqual(len(result.data["findings"]), 1)

    def test_an_unparseable_last_block_falls_back_to_the_one_before(self):
        first = '```json\n{"risk": "Low", "findings": []}\n```'
        second = '```json\n{"risk": "High", "findings": [,]}\n```'
        result = parse_review(f"{first}\n{second}")
        self.assertTrue(result.ok)
        self.assertEqual(result.data["risk"], "Low")


# A prompt-v2 report: prose findings in the skill's format, plus a metadata-only
# JSON block. The `findings` array here is the pre-v2 shape the model used to
# condense into — kept in the fixture so the test can prove it is ignored.
PROSE_TRUTH = """Reviewed: 98f950e34e578, whole branch vs origin/release

[Critical] apps/timesheet/service/separator.py:19-56 — request-based split breaks overtime on OFF/REST/HOLIDAY days
Failure: Company with `overtime_based_on_request=True` and `enable_ot_rest_day=True`; employee works Sat 09:00-13:00 (4h) with an approved OT request → `get_working_hours_of_a_day("saturday")` returns 0 for an OFF/REST day (apps/leave/models.py:3023), so line 36 never sets overtime and the whole worked
duration stays as regular duration and pays no synced OT.
Fix: Handle non-working days before the working-hours threshold. Add separator tests for OFF/REST/HOLIDAY.

[Critical] apps/timesheet/service/calculator.py:27-34 — enabling `overtime_based_on_request` together with `overtime_based_on_start_and_end_time` silently drops start/end-time overtime
Failure: Both flags can be set independently via CompanySettingsSerializer/CompanyOvertimeSettingsSerializer (apps/timesheet/serializers.py:71-74, 90-93; no mutual-exclusion validation anywhere). Work 08:00-20:00 vs schedule 09:00-18:00 → separator total = 8h, not > 8h → overtime 0, time_synced 0, approved OT unpaid.
Fix: When `overtime_based_on_request` is on, skip the start/end-time deduction in `calculate_overtime`. Add a both-flags-on test.

Ticket gaps:
- "Split timesheets with request-based overtime" — partly.

```
Reviewed: 98f950e34e578, whole branch vs origin/release
Tests: not run — read-only review
Self-review: 2 found, 0 fixed (read-only), open: 2 Critical
Risk: High — overtime money calculation
Ticket: gaps: split not finished
Not verified: tests not run
```

```json
{
  "reviewed_sha": "98f950e34e578",
  "risk": "High",
  "risk_reason": "Overtime money calculation across separators",
  "uat": ["Rest day OT is paid"],
  "findings": [
    {"severity": "Critical", "file": "apps/timesheet/service/separator.py", "lines": "19-56", "title": "Request-based split zeroes overtime on non-working days", "failure": "enable_ot_rest_day company, overtime_based_on_request on -> approved OT is unpaid.", "fix": "Treat duration+overtime as actual OT."},
    {"severity": "Critical", "file": "apps/timesheet/service/calculator.py", "lines": "27-34", "title": "Both overtime flags on: start/end-time overtime deducted by calculator is lost in new separator", "failure": "Both flags settable via serializers with no mutual-exclusion validation. Approved OT unpaid.", "fix": "Skip the deduction."}
  ],
  "ticket_gaps": [{"item": "Split timesheets with request-based overtime", "status": "partly"}],
  "tests": "not run — read-only review",
  "not_verified": "tests not run"
}
```
"""


class CastingReviewTest(unittest.TestCase):
    """Prompt v2: prose is truth; the JSON block is metadata only."""

    def setUp(self):
        self.result = parse_review(PROSE_TRUTH)

    def test_prose_findings_win_over_the_condensed_json_copy(self):
        self.assertTrue(self.result.ok)
        self.assertEqual(self.result.findings_source, "prose")
        findings = self.result.data["findings"]
        self.assertEqual(len(findings), 2)
        self.assertEqual(
            [finding["severity"] for finding in findings], ["Critical", "Critical"]
        )

    def test_failure_is_verbatim_not_the_json_rewrite(self):
        failure = self.result.data["findings"][1]["failure"]
        self.assertIn("CompanySettingsSerializer", failure)
        self.assertIn("apps/timesheet/serializers.py:71-74", failure)
        self.assertIn("no mutual-exclusion validation anywhere", failure)
        # The JSON block's condensed rewrite must not win.
        self.assertNotIn("Both flags settable via serializers", failure)

    def test_title_is_verbatim_from_the_prose(self):
        title = self.result.data["findings"][1]["title"]
        self.assertTrue(title.startswith("enabling `overtime_based_on_request`"))
        self.assertIn("silently drops start/end-time overtime", title)
        self.assertNotEqual(
            title, "Both overtime flags on: start/end-time overtime deducted by calculator is lost in new separator"
        )

    def test_wrapped_failure_lines_collapse_to_single_spaces(self):
        failure = self.result.data["findings"][0]["failure"]
        self.assertIn(
            "so line 36 never sets overtime and the whole worked duration stays as "
            "regular duration and pays no synced OT.",
            failure,
        )
        self.assertNotIn("\n", failure)

    def test_fix_is_verbatim(self):
        self.assertEqual(
            self.result.data["findings"][1]["fix"],
            "When `overtime_based_on_request` is on, skip the start/end-time "
            "deduction in `calculate_overtime`. Add a both-flags-on test.",
        )


class ProcessFindingTest(unittest.TestCase):
    def test_no_labels_means_the_body_is_the_failure(self):
        text = (
            "[Major] process — the branch mixes two tickets\n"
            "PRODUCT-6010 and PRODUCT-6999 changes are in one branch.\n\n"
            "Ticket gaps:\n- none\n"
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.findings_source, "prose")
        finding = result.data["findings"][0]
        self.assertEqual(finding["file"], "process")
        self.assertIsNone(finding["lines"])
        self.assertEqual(
            finding["failure"],
            "PRODUCT-6010 and PRODUCT-6999 changes are in one branch.",
        )
        self.assertEqual(finding["fix"], "")


# Prompt v5: the finding body is split into labelled sections, and the legacy
# `Failure:` label is read as the Technical evidence.
STRUCTURED_REVIEW = """[Critical] apps/timesheet/service/calculator.py:27-34 — approved request overtime is dropped on a rest day

Summary: Approved overtime on a rest day is paid as regular time, so the
employee loses the extra pay.
When does it happen:
- The company has request-based overtime on and overtime on rest days is also
  enabled.
- The employee works a rest day with an approved overtime request.
Root cause:
1. The working-hours lookup treats the rest day as non-working and returns
   zero, so the separator never sets the overtime duration.
2. The synced-overtime calculation also returns zero, so the pay item
   recommendation is left as None.
Impact:
- The approved overtime hours are paid as regular time, so the employee is
  underpaid for the hours worked.
- The payslip shows no overtime line, so payroll cannot see that the overtime
  was dropped.
Technical evidence: The company enables request-based overtime through
`CompanySettingsSerializer`, and nothing stops it from also enabling overtime on
rest days. For a rest day, the working-hours lookup returns 0
(`apps/leave/models.py:3023`), so the separator's overtime branch never runs and
the worked duration stays regular. `calculate_time_synced` then returns 0 at
`apps/timesheet/service/calculator.py:494`, so the pay item recommendation is
None. The same hours on a normal working day pay 4h of overtime, which is the
contrasting case.
Fix: Handle the rest day before the working-hours threshold. Add a separator test for OFF, REST and HOLIDAY days.
"""


class StructuredProseTest(unittest.TestCase):
    def setUp(self):
        self.result = parse_review(STRUCTURED_REVIEW)
        self.finding = self.result.data["findings"][0]

    def test_sections_are_parsed_and_verbatim(self):
        self.assertEqual(
            self.finding["summary"],
            "Approved overtime on a rest day is paid as regular time, so the "
            "employee loses the extra pay.",
        )
        self.assertEqual(
            self.finding["when"],
            [
                "The company has request-based overtime on and overtime on rest "
                "days is also enabled.",
                "The employee works a rest day with an approved overtime request.",
            ],
        )
        self.assertEqual(
            self.finding["root_cause"],
            [
                "The working-hours lookup treats the rest day as non-working and "
                "returns zero, so the separator never sets the overtime duration.",
                "The synced-overtime calculation also returns zero, so the pay item "
                "recommendation is left as None.",
            ],
        )
        self.assertEqual(
            self.finding["impact"],
            [
                "The approved overtime hours are paid as regular time, so the "
                "employee is underpaid for the hours worked.",
                "The payslip shows no overtime line, so payroll cannot see that the "
                "overtime was dropped.",
            ],
        )

    def test_markers_and_numbering_are_stripped(self):
        for item in self.finding["when"] + self.finding["impact"]:
            self.assertFalse(item.startswith(("-", "•", "*")))
        for item in self.finding["root_cause"]:
            self.assertFalse(item.startswith("1. "))
            self.assertFalse(item.startswith("2. "))

    def test_failure_is_the_evidence_so_old_consumers_see_the_text(self):
        self.assertEqual(self.finding["failure"], self.finding["evidence"])
        self.assertIn("apps/leave/models.py:3023", self.finding["evidence"])
        self.assertIn("apps/timesheet/service/calculator.py:494", self.finding["evidence"])
        self.assertIn("4h of overtime", self.finding["evidence"])

    def test_fix_stays_verbatim(self):
        self.assertEqual(
            self.finding["fix"],
            "Handle the rest day before the working-hours threshold. Add a "
            "separator test for OFF, REST and HOLIDAY days.",
        )

    def test_header_and_location_are_unchanged(self):
        self.assertEqual(self.finding["severity"], "Critical")
        self.assertEqual(self.finding["file"], "apps/timesheet/service/calculator.py")
        self.assertEqual(self.finding["lines"], "27-34")
        self.assertEqual(self.finding["title"], "approved request overtime is dropped on a rest day")


class PartialDriftTest(unittest.TestCase):
    def test_summary_plus_legacy_failure_uses_the_failure_as_evidence(self):
        text = (
            "[Major] apps/payroll/my/calculators/overtime.py:41 — legacy body with a summary\n"
            "\n"
            "Summary: The rate is not pro-rated for a mid-month joiner, so they are overpaid.\n"
            "Failure: An employee who joins mid-month gets a full month of overtime pay.\n"
            "Fix: Pro-rate by the days employed.\n"
        )
        finding = parse_review(text).data["findings"][0]
        self.assertEqual(
            finding["summary"],
            "The rate is not pro-rated for a mid-month joiner, so they are overpaid.",
        )
        self.assertEqual(finding["when"], [])
        self.assertEqual(finding["root_cause"], [])
        self.assertEqual(finding["impact"], [])
        self.assertEqual(
            finding["evidence"],
            "An employee who joins mid-month gets a full month of overtime pay.",
        )
        self.assertEqual(finding["failure"], finding["evidence"])
        self.assertEqual(finding["fix"], "Pro-rate by the days employed.")

    def test_no_evidence_falls_back_to_the_sections_for_failure(self):
        text = (
            "[Major] apps/money.py:9 — sections without evidence\n"
            "Summary: The summary line.\n"
            "When does it happen:\n"
            "- A full condition sentence.\n"
            "Impact:\n"
            "- A full consequence sentence.\n"
            "Fix: Fix it.\n"
        )
        finding = parse_review(text).data["findings"][0]
        self.assertEqual(finding["evidence"], "")
        self.assertEqual(
            finding["failure"],
            "The summary line. A full condition sentence. A full consequence sentence.",
        )
        self.assertEqual(finding["fix"], "Fix it.")

    def test_question_mark_and_alternative_markers(self):
        text = (
            "[Major] a.py:9 — tolerated label variance\n"
            "Summary: One full sentence.\n"
            "When does it happen?\n"
            "The flag is on and the day is a rest day.\n"
            "Root cause:\n"
            "1) the lookup returns zero, so the branch is skipped.\n"
            "2) the total stays regular.\n"
            "Impact:\n"
            "* overtime is unpaid, so the employee is underpaid.\n"
            "Technical evidence: the full narrative.\n"
        )
        finding = parse_review(text).data["findings"][0]
        self.assertEqual(finding["when"], ["The flag is on and the day is a rest day."])
        self.assertEqual(
            finding["root_cause"],
            [
                "the lookup returns zero, so the branch is skipped.",
                "the total stays regular.",
            ],
        )
        self.assertEqual(
            finding["impact"],
            ["overtime is unpaid, so the employee is underpaid."],
        )
        self.assertEqual(finding["evidence"], "the full narrative.")
        self.assertEqual(finding["failure"], "the full narrative.")


class StructuredJsonFallbackTest(unittest.TestCase):
    def _finding(self, payload_item):
        text = "```json\n" + json.dumps(
            {"risk": "Major" if False else "Medium", "findings": [payload_item]}
        ) + "\n```"
        return parse_review(text).data["findings"][0]

    def test_sections_pass_through_when_present(self):
        finding = self._finding(
            {
                "severity": "Major",
                "file": "a.py",
                "lines": "7",
                "title": "t",
                "failure": "f",
                "fix": "x",
                "summary": "  s  ",
                "when": [" one ", "", "two"],
                "root_cause": ["step"],
                "impact": [],
                "evidence": "e",
            }
        )
        self.assertEqual(finding["summary"], "s")
        self.assertEqual(finding["when"], ["one", "two"])
        self.assertEqual(finding["root_cause"], ["step"])
        self.assertEqual(finding["impact"], [])
        self.assertEqual(finding["evidence"], "e")

    def test_no_sections_keeps_the_pre_v5_shape(self):
        finding = self._finding(
            {
                "severity": "Major",
                "file": "a.py",
                "lines": "7",
                "title": "t",
                "failure": "f",
                "fix": "x",
            }
        )
        self.assertEqual(
            set(finding), {"severity", "file", "lines", "title", "failure", "fix"}
        )


class LegacyShapeTest(unittest.TestCase):
    def test_legacy_prose_findings_keep_the_exact_dict_shape(self):
        findings = parse_review(MESSY_REVIEW).data["findings"]
        for finding in findings:
            self.assertEqual(
                set(finding),
                {"severity", "file", "lines", "title", "failure", "fix"},
            )


class FindingsFallbackTest(unittest.TestCase):
    def test_json_findings_are_used_when_the_prose_has_no_headers(self):
        text = (
            "Reviewed: abc123, nothing reportable in prose form.\n\n"
            '```json\n{"risk": "Medium", "findings": [{"severity": "Major", '
            '"file": "a.py", "lines": "7", "title": "t", "failure": "f", '
            '"fix": "x"}]}\n```'
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.findings_source, "json")
        self.assertEqual(result.data["findings"][0]["file"], "a.py")

    def test_clean_prose_and_empty_json_give_no_findings(self):
        text = (
            "Self-review: no Security, Critical or Major findings\n\n"
            '```json\n{"risk": "Low", "findings": []}\n```'
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.findings_source, "none")
        self.assertEqual(result.data["findings"], [])

    def test_prose_findings_without_a_json_block_are_still_a_review(self):
        text = (
            "[Critical] apps/money.py:9 — tax is wrong\n"
            "Failure: any amount over 1000 is taxed twice.\n"
            "Fix: tax once.\n"
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.findings_source, "prose")
        self.assertIsNone(result.data["risk"])
        # A blocking finding still forces the effective risk up.
        self.assertEqual(result.data["risk_effective"], "High")
        self.assertEqual(result.data["findings"][0]["failure"], "any amount over 1000 is taxed twice.")

    def test_metadata_only_block_with_no_findings_is_a_clean_review(self):
        text = (
            "Self-review: no Security, Critical or Major findings\n\n"
            "```json\n"
            '{"reviewed_sha": "abc", "risk": "Low", "risk_reason": "docs", '
            '"uat": [], "ticket_gaps": [], "tests": "n/a", "not_verified": ""}\n'
            "```"
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.findings_source, "none")
        self.assertEqual(result.data["findings"], [])
        self.assertEqual(result.data["risk"], "Low")

    def test_metadata_only_block_still_uses_prose_findings(self):
        text = (
            "[Major] a.py:3 — alpha\nFailure: a fails.\n\n"
            "```json\n"
            '{"risk": "Medium", "uat": [], "ticket_gaps": [], "tests": "", '
            '"not_verified": ""}\n'
            "```"
        )
        result = parse_review(text)
        self.assertTrue(result.ok)
        self.assertEqual(result.findings_source, "prose")
        self.assertEqual(result.data["findings"][0]["title"], "alpha")
        self.assertEqual(result.data["risk"], "Medium")

    def test_same_severity_keeps_prose_order_after_sort(self):
        text = (
            "[Major] z.py:1 — zed\nFailure: z fails.\n\n"
            "[Critical] m.py:2 — money\nFailure: m fails.\n\n"
            "[Major] a.py:3 — alpha\nFailure: a fails.\n"
        )
        result = parse_review(text)
        self.assertEqual(result.findings_source, "prose")
        self.assertEqual(
            [finding["title"] for finding in result.data["findings"]],
            # Security < Critical < Major, stable within a severity: the two
            # Majors keep report order (z.py before a.py), not file order.
            ["money", "zed", "alpha"],
        )


class ExtractTextTest(unittest.TestCase):
    def test_ndjson_text_parts_only(self):
        events = "\n".join(
            [
                json.dumps(
                    {
                        "type": "step_start",
                        "part": {"type": "step-start", "sessionID": "ses_1"},
                    }
                ),
                "not json at all — a launcher notice",
                json.dumps(
                    {
                        "type": "text",
                        "part": {
                            "type": "text",
                            "text": "Reviewed: abc123",
                            "time": {"start": 1, "end": 2},
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "tool_use",
                        "part": {
                            "type": "tool",
                            "tool": "bash",
                            "state": {"input": {"command": "git diff", "text": "SECRET"}},
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "text",
                        "part": {"type": "text", "text": "Risk: High"},
                    }
                ),
            ]
        )
        text = extract_text(events)
        self.assertEqual(text, "Reviewed: abc123\nRisk: High")

    def test_plain_text_falls_back_to_raw_stdout(self):
        self.assertEqual(extract_text("Reviewed: abc\nRisk: Low"), "Reviewed: abc\nRisk: Low")

    def test_no_assistant_text_returns_raw_stream(self):
        stream = json.dumps({"type": "step_finish", "part": {"type": "step-finish"}})
        self.assertEqual(extract_text(stream), stream)


class ExtractUsageTest(unittest.TestCase):
    """Cost and tokens come from the step-finish parts, summed per run."""

    def test_multi_step_stream_sums_every_step(self):
        events = "\n".join(
            [
                json.dumps(
                    {"type": "step_start", "part": {"type": "step-start"}}
                ),
                json.dumps(
                    {
                        "type": "text",
                        "part": {"type": "text", "text": "Reviewed: abc123"},
                    }
                ),
                "not json at all — a launcher notice",
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "type": "step-finish",
                            "cost": 0.0358,
                            "tokens": {
                                "input": 4,
                                "output": 4,
                                "reasoning": 0,
                                "cache": {"read": 14307, "write": 0},
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "type": "step-finish",
                            "cost": 0.01,
                            "tokens": {
                                "input": 1200,
                                "output": 260,
                                "reasoning": 31,
                                "cache": {"read": 0, "write": 512},
                            },
                        },
                    }
                ),
            ]
        )
        usage = extract_usage(events)
        self.assertAlmostEqual(usage["cost_usd"], 0.0458)
        self.assertEqual(
            usage["tokens"],
            {
                "input": 1204,
                "output": 264,
                "reasoning": 31,
                "cache_read": 14307,
                "cache_write": 512,
            },
        )

    def test_part_at_top_level_is_read_too(self):
        event = json.dumps(
            {
                "type": "step_finish",
                "cost": 0.5,
                "tokens": {"input": 10, "output": 2, "cache": {"read": 3}},
            }
        )
        usage = extract_usage(event)
        self.assertAlmostEqual(usage["cost_usd"], 0.5)
        self.assertEqual(usage["tokens"]["input"], 10)
        self.assertEqual(usage["tokens"]["reasoning"], 0)
        self.assertEqual(usage["tokens"]["cache_read"], 3)
        self.assertEqual(usage["tokens"]["cache_write"], 0)

    def test_missing_fields_count_as_zero(self):
        event = json.dumps({"type": "step_finish", "part": {"type": "step-finish"}})
        usage = extract_usage(event)
        self.assertEqual(usage["cost_usd"], 0.0)
        self.assertEqual(set(usage["tokens"].values()), {0})
        self.assertEqual(usage["tokens"]["input"], 0)

    def test_empty_stream_is_zero(self):
        self.assertEqual(
            extract_usage(""),
            {
                "cost_usd": 0.0,
                "tokens": {
                    "input": 0,
                    "output": 0,
                    "reasoning": 0,
                    "cache_read": 0,
                    "cache_write": 0,
                },
            },
        )

    def test_garbage_and_non_object_lines_never_raise(self):
        self.assertEqual(extract_usage("[1, 2, 3]\n{\nnull\n")["cost_usd"], 0.0)
        # A step-finish whose numbers are the wrong shape still parses as zeros.
        event = json.dumps(
            {
                "type": "step_finish",
                "part": {"type": "step-finish", "cost": "free", "tokens": [1]},
            }
        )
        usage = extract_usage(event)
        self.assertEqual(usage["cost_usd"], 0.0)
        self.assertEqual(usage["tokens"]["input"], 0)


if __name__ == "__main__":
    unittest.main()


# A trimmed `claude -p --output-format stream-json --verbose` run: a tool call,
# its (denied) result, thinking, the final text, and the closing result event.
CLAUDE_STREAM = "\n".join(
    json.dumps(event)
    for event in [
        {"type": "system", "subtype": "init", "model": "claude-haiku-5-5",
         "tools": ["Bash", "Glob", "Grep", "Read"], "permissionMode": "dontAsk"},
        {"type": "assistant", "message": {
            "id": "msg_1", "role": "assistant",
            "content": [{"type": "tool_use", "id": "toolu_1", "name": "Bash",
                         "input": {"command": "git diff HEAD~1 HEAD"}}],
            "usage": {"input_tokens": 6, "output_tokens": 16}}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": False,
             "content": "[Critical] not/a/finding.py:1 — tool output, not prose"}]}},
        {"type": "assistant", "message": {
            "id": "msg_2", "role": "assistant",
            "content": [{"type": "thinking", "thinking": "secret reasoning",
                         "signature": "abc"}],
            "usage": {"input_tokens": 6, "output_tokens": 3}}},
        {"type": "assistant", "message": {
            "id": "msg_3", "role": "assistant",
            "content": [{"type": "text", "text": "Self-review: one finding.\n"},
                        {"type": "text", "text": "[Major] pay.py:2 — mean, not sum"}],
            "usage": {"input_tokens": 6, "output_tokens": 40}}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}},
        {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
         "result": "[Major] pay.py:2 — mean, not sum",
         "total_cost_usd": 0.00205357,
         "usage": {"input_tokens": 6, "output_tokens": 1064,
                   "cache_read_input_tokens": 25077,
                   "cache_creation_input_tokens": 6351,
                   "output_tokens_details": {"thinking_tokens": 184}}},
    ]
)


class ClaudeStreamTest(unittest.TestCase):
    def test_text_is_assistant_prose_only_and_not_duplicated_by_result(self):
        text = extract_text_claude(CLAUDE_STREAM)
        self.assertEqual(
            text, "Self-review: one finding.\n[Major] pay.py:2 — mean, not sum"
        )
        self.assertNotIn("secret reasoning", text)
        self.assertNotIn("tool output", text)
        self.assertEqual(text.count("mean, not sum"), 1)

    def test_text_falls_back_to_result_then_raw_output(self):
        only_result = json.dumps({"type": "result", "result": "from result"})
        self.assertEqual(extract_text_claude(only_result), "from result")
        self.assertEqual(extract_text_claude("plain output"), "plain output")
        self.assertEqual(extract_text_claude(""), "")

    def test_usage_comes_from_the_result_event(self):
        usage = extract_usage_claude(CLAUDE_STREAM)
        self.assertEqual(usage["cost_usd"], 0.002054)
        self.assertEqual(
            usage["tokens"],
            {"input": 6, "output": 1064, "reasoning": 184,
             "cache_read": 25077, "cache_write": 6351},
        )

    def test_usage_without_result_sums_assistant_messages_once_per_id(self):
        lines = CLAUDE_STREAM.splitlines()
        # Drop the result and repeat a message: ids are counted once.
        truncated = "\n".join(lines[:-1] + [lines[1]])
        usage = extract_usage_claude(truncated)
        self.assertEqual(usage["cost_usd"], 0.0)
        self.assertEqual(usage["tokens"]["output"], 16 + 3 + 40)

    def test_odd_input_never_raises(self):
        junk = "not json\n[1, 2]\n{\"type\": \"assistant\", \"message\": 5}\n" \
               "{\"type\": \"result\", \"usage\": \"x\", \"total_cost_usd\": \"y\"}\n\n"
        self.assertEqual(extract_text_claude(junk), junk)
        usage = extract_usage_claude(junk)
        self.assertEqual(usage["cost_usd"], 0.0)
        self.assertEqual(sum(usage["tokens"].values()), 0)
        self.assertEqual(extract_usage_claude(None)["cost_usd"], 0.0)  # type: ignore[arg-type]
