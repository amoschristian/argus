"""The payroll rules, without a network or a database."""

import unittest

from argus.config import TrackerSettings
from argus.tracker import judge


def settings(path_patterns=("apps/payroll/", "payitem")) -> TrackerSettings:
    return TrackerSettings(
        enabled=True,
        repos=(),
        interval_seconds=300,
        lookback_days=7,
        path_patterns=tuple(path_patterns),
        keywords=("payroll", "pay item", "payslip"),
        jev=True,
        jev_threshold=0.6,
    )


def pull_request(title: str, branch: str = "PRODUCT-1", description: str = "") -> dict:
    return {
        "title": title,
        "description": description,
        "source": {"branch": {"name": branch}},
        "destination": {"branch": {"name": "release"}},
    }


class JudgeTest(unittest.TestCase):
    def test_matched_path_wins(self):
        verdict = judge(
            pull_request("PRODUCT-1: tidy up"),
            ["apps/payroll/calculators/statutory.py"],
            settings(),
            ("apps/payroll/",),
        )
        self.assertTrue(verdict.payroll)
        self.assertEqual(verdict.reason, "path")
        self.assertEqual(verdict.paths, ["apps/payroll/calculators/statutory.py"])

    def test_keyword_in_title(self):
        verdict = judge(pull_request("PRODUCT-2: fix payslip total"), [], settings(), ())
        self.assertTrue(verdict.payroll)
        self.assertEqual(verdict.reason, "summary")
        self.assertEqual(verdict.terms, ["payslip"])

    def test_keyword_is_case_and_space_insensitive(self):
        verdict = judge(pull_request("PRODUCT-3: Pay   Item rounding"), [], settings(), ())
        self.assertEqual(verdict.terms, ["pay item"])

    def test_unrelated_pr_is_not_payroll(self):
        verdict = judge(
            pull_request("PRODUCT-4: attendance import"),
            ["apps/timesheet/views.py"],
            settings(),
            ("apps/payroll/",),
        )
        self.assertFalse(verdict.payroll)
        self.assertEqual(verdict.reason, "")

    def test_repo_patterns_are_not_the_global_ones(self):
        # Payroll in yuvo-web lives under src/modules/Payroll/, which the
        # yuvohub pattern misses; each repo carries its own list.
        verdict = judge(
            pull_request("PRODUCT-5: payslip pdf"),
            ["src/modules/Payroll/components/Header.vue"],
            settings(),
            ("payroll", "payslip"),
        )
        self.assertTrue(verdict.payroll)
        self.assertEqual(verdict.reason, "path")


if __name__ == "__main__":
    unittest.main()
