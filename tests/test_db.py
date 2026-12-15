"""Pull-request storage: the payroll default, the all-PRs query, and migration."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from argus.db import Database


OLD_SCHEMA = """
CREATE TABLE pull_requests (
    id INTEGER PRIMARY KEY,
    repo TEXT NOT NULL,
    pr_id INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '',
    source_branch TEXT NOT NULL DEFAULT '',
    destination_branch TEXT NOT NULL DEFAULT '',
    source_commit TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    updated_on TEXT NOT NULL DEFAULT '',
    file_count INTEGER NOT NULL DEFAULT 0,
    matched_paths TEXT NOT NULL DEFAULT '[]',
    matched_terms TEXT NOT NULL DEFAULT '[]',
    reason TEXT NOT NULL DEFAULT '',
    jev_payroll REAL,
    created_at REAL NOT NULL,
    UNIQUE(repo, pr_id)
);
"""


def add(database, pr_id, *, payroll, draft, state="OPEN", repo="theomarshal/yuvohub"):
    """One pull request, with the fields the board never varies."""
    database.upsert_pull_request(
        repo=repo,
        pr_id=pr_id,
        title=f"PRODUCT-{pr_id}: change",
        author="Ada Lovelace",
        state=state,
        source_branch=f"PRODUCT-{pr_id}",
        destination_branch="release",
        url=f"https://example.test/{pr_id}",
        source_commit=f"commit-{pr_id}",
        updated_on=f"2026-01-{pr_id:02d}T00:00:00+00:00",
        file_count=3,
        matched_paths=["apps/payroll/calculators/statutory.py"] if payroll else [],
        matched_terms=[],
        reason="path" if payroll else "",
        jev_payroll=None,
        payroll=payroll,
        draft=draft,
    )


class PullRequestQueryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.database = Database(Path(self._tmp.name) / "argus.db")

    def tearDown(self):
        self._tmp.cleanup()

    def test_default_is_payroll_non_draft_only(self):
        add(self.database, 1, payroll=True, draft=False)
        add(self.database, 2, payroll=True, draft=True)
        add(self.database, 3, payroll=False, draft=False)

        rows = self.database.get_pull_requests()

        self.assertEqual([row.pr_id for row in rows], [1])
        self.assertTrue(rows[0].payroll)
        self.assertFalse(rows[0].draft)

    def test_all_returns_every_open_pull_request(self):
        add(self.database, 1, payroll=True, draft=False)
        add(self.database, 2, payroll=True, draft=True)
        add(self.database, 3, payroll=False, draft=False)

        rows = self.database.get_pull_requests(payroll_only=False, include_drafts=True)

        self.assertEqual(sorted(row.pr_id for row in rows), [1, 2, 3])
        self.assertEqual({row.pr_id for row in rows if row.payroll}, {1, 2})
        self.assertEqual({row.pr_id for row in rows if row.draft}, {2})

    def test_count_open_matches_the_default(self):
        add(self.database, 1, payroll=True, draft=False)
        add(self.database, 2, payroll=True, draft=True)
        add(self.database, 3, payroll=False, draft=False)
        add(self.database, 4, payroll=True, draft=False, state="MERGED")

        self.assertEqual(self.database.count_open(), 1)

    def test_closed_rows_stay_out_of_both_queries(self):
        add(self.database, 1, payroll=False, draft=False, state="DECLINED")

        self.assertEqual(self.database.get_pull_requests(), [])
        self.assertEqual(
            self.database.get_pull_requests(payroll_only=False, include_drafts=True), []
        )

    def test_flags_flip_on_upsert(self):
        add(self.database, 1, payroll=True, draft=True)
        self.assertEqual(self.database.get_pull_requests(), [])

        add(self.database, 1, payroll=False, draft=False)

        rows = self.database.get_pull_requests(payroll_only=False, include_drafts=True)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0].payroll)
        self.assertFalse(rows[0].draft)

    def test_touch_flips_payroll_and_draft(self):
        add(self.database, 1, payroll=False, draft=True)
        self.database.touch_pull_request(
            repo="theomarshal/yuvohub",
            pr_id=1,
            title="PRODUCT-1: change",
            author="Ada Lovelace",
            state="OPEN",
            updated_on="2026-01-01T00:00:00+00:00",
            payroll=True,
            draft=False,
        )

        rows = self.database.get_pull_requests()
        self.assertEqual([row.pr_id for row in rows], [1])

    def test_closing_a_pull_request_clears_the_draft_flag(self):
        add(self.database, 1, payroll=True, draft=True)

        self.database.set_pull_request_state("theomarshal/yuvohub", 1, "MERGED")

        pr = self.database.get_pull_request("theomarshal/yuvohub", 1)
        assert pr is not None
        self.assertEqual(pr.state, "MERGED")
        self.assertFalse(pr.draft)

    def test_fresh_schema_has_the_flags(self):
        columns = {
            row["name"]
            for row in self.database._connect().execute(
                "PRAGMA table_info(pull_requests)"
            )
        }

        self.assertIn("payroll", columns)
        self.assertIn("draft", columns)


OLD_REVIEWS_SCHEMA = """
CREATE TABLE reviews (
    id INTEGER PRIMARY KEY,
    repo TEXT NOT NULL,
    pr_id INTEGER NOT NULL,
    source_commit TEXT NOT NULL DEFAULT '',
    run_no INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT '',
    prompt_version INTEGER,
    model TEXT NOT NULL DEFAULT '',
    started_at REAL,
    finished_at REAL,
    duration_sec REAL,
    risk_model TEXT NOT NULL DEFAULT '',
    risk_effective TEXT NOT NULL DEFAULT '',
    risk_reason TEXT NOT NULL DEFAULT '',
    uat_json TEXT NOT NULL DEFAULT '',
    findings_json TEXT NOT NULL DEFAULT '',
    findings_source TEXT NOT NULL DEFAULT '',
    ticket_gaps_json TEXT NOT NULL DEFAULT '',
    tests TEXT NOT NULL DEFAULT '',
    not_verified TEXT NOT NULL DEFAULT '',
    cost_usd REAL,
    tokens_json TEXT NOT NULL DEFAULT '',
    result_text TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    UNIQUE(repo, pr_id, source_commit, run_no)
);
"""

OLD_REVIEWS_SCHEMA_MINIMAL = """
CREATE TABLE reviews (
    id INTEGER PRIMARY KEY,
    repo TEXT NOT NULL,
    pr_id INTEGER NOT NULL,
    source_commit TEXT NOT NULL DEFAULT '',
    run_no INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'queued',
    prompt_version INTEGER,
    model TEXT NOT NULL DEFAULT '',
    started_at REAL,
    finished_at REAL,
    duration_sec REAL,
    risk_model TEXT NOT NULL DEFAULT '',
    risk_effective TEXT NOT NULL DEFAULT '',
    risk_reason TEXT NOT NULL DEFAULT '',
    uat_json TEXT NOT NULL DEFAULT '',
    findings_json TEXT NOT NULL DEFAULT '',
    ticket_gaps_json TEXT NOT NULL DEFAULT '',
    tests TEXT NOT NULL DEFAULT '',
    not_verified TEXT NOT NULL DEFAULT '',
    result_text TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    UNIQUE(repo, pr_id, source_commit, run_no)
);
"""


class ReviewTargetTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.database = Database(Path(self._tmp.name) / "argus.db")
        self.repo = "theomarshal/yuvohub"

    def tearDown(self):
        self._tmp.cleanup()

    def test_fresh_schema_has_target_columns_and_nullable_pr_id(self):
        info = {
            row["name"]: row
            for row in self.database._connect().execute(
                "PRAGMA table_info(reviews)"
            )
        }
        for name in ("target_kind", "subject_key", "branch", "base_branch"):
            self.assertIn(name, info)
        self.assertEqual(info["pr_id"]["notnull"], 0)

    def test_pr_create_remains_backward_compatible(self):
        review = self.database.create_review(
            repo=self.repo,
            pr_id=7,
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )
        self.assertEqual(review.target_kind, "pr")
        self.assertEqual(review.subject_key, "pr:7")
        self.assertEqual(review.pr_id, 7)
        self.assertEqual(review.branch, "")
        self.assertEqual(review.base_branch, "")
        self.assertEqual([r.id for r in self.database.get_reviews(self.repo, 7)], [review.id])
        self.assertEqual(self.database.get_local_reviews(self.repo, "main"), [])

    def test_local_create_get_and_filtering(self):
        first = self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )
        second = self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit="commit-2",
            model="model-x",
            prompt_version=7,
        )
        other = self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/other",
            base_branch="uat",
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )

        self.assertIsNone(first.pr_id)
        self.assertEqual(first.target_kind, "local")
        self.assertEqual(first.subject_key, "local:feature/PAYROLL-1")
        self.assertEqual(first.branch, "feature/PAYROLL-1")
        self.assertEqual(first.base_branch, "uat")

        reviews = self.database.get_local_reviews(self.repo, "feature/PAYROLL-1")
        self.assertEqual([r.id for r in reviews], [second.id, first.id])
        self.assertEqual(
            [r.id for r in self.database.get_local_reviews(self.repo, "feature/other")],
            [other.id],
        )
        self.assertEqual(
            [
                r.id
                for r in self.database.get_local_reviews_for_commit(
                    self.repo, "feature/PAYROLL-1", "commit-1", "uat"
                )
            ],
            [first.id],
        )

    def test_same_commit_different_base_creates_new_run_no(self):
        first = self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )
        second = self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="release",
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )
        third = self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )

        self.assertEqual([first.run_no, second.run_no, third.run_no], [1, 2, 3])
        self.assertEqual(
            [
                r.id
                for r in self.database.get_local_reviews_for_commit(
                    self.repo, "feature/PAYROLL-1", "commit-1", "release"
                )
            ],
            [second.id],
        )

    def test_pr_get_reviews_only_returns_pr_rows(self):
        pr_review = self.database.create_review(
            repo=self.repo,
            pr_id=7,
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )
        self.database.create_review(
            repo=self.repo,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit="commit-1",
            model="model-x",
            prompt_version=7,
        )

        self.assertEqual(
            [r.id for r in self.database.get_reviews(self.repo, 7)], [pr_review.id]
        )
        self.assertEqual(
            [
                r.id
                for r in self.database.get_reviews_for_commit(
                    self.repo, 7, "commit-1"
                )
            ],
            [pr_review.id],
        )

    def test_create_review_validates_target_identity(self):
        with self.assertRaises(ValueError):
            self.database.create_review(
                repo=self.repo,
                target_kind="local",
                branch="",
                base_branch="uat",
                source_commit="c",
                model="m",
                prompt_version=7,
            )
        with self.assertRaises(ValueError):
            self.database.create_review(
                repo=self.repo,
                target_kind="local",
                branch="b",
                base_branch="",
                source_commit="c",
                model="m",
                prompt_version=7,
            )
        with self.assertRaises(ValueError):
            self.database.create_review(
                repo=self.repo,
                pr_id=1,
                branch="b",
                source_commit="c",
                model="m",
                prompt_version=7,
            )


class MigrationTest(unittest.TestCase):
    def test_existing_rows_become_payroll_and_not_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "argus.db"
            conn = sqlite3.connect(path)
            conn.executescript(OLD_SCHEMA)
            conn.execute(
                "INSERT INTO pull_requests (repo, pr_id, title, author, state, "
                "source_branch, destination_branch, source_commit, url, updated_on, "
                "file_count, matched_paths, matched_terms, reason, jev_payroll, "
                "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "theomarshal/yuvohub", 7, "PRODUCT-7: payroll", "Ada Lovelace",
                    "OPEN", "PRODUCT-7", "release", "old-commit", "https://example.test/7",
                    "2025-12-01T00:00:00+00:00", 2, '["apps/payroll/x.py"]', "[]",
                    "path", None, 0.0,
                ),
            )
            conn.commit()
            conn.close()

            database = Database(path)
            rows = database.get_pull_requests()

            self.assertEqual([row.pr_id for row in rows], [7])
            self.assertTrue(rows[0].payroll)
            self.assertFalse(rows[0].draft)

    def test_old_reviews_migrate_to_pr_target_and_preserve_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "argus.db"
            conn = sqlite3.connect(path)
            conn.executescript(OLD_REVIEWS_SCHEMA)
            conn.execute(
                "INSERT INTO reviews (repo, pr_id, source_commit, run_no, status, "
                "stage, prompt_version, model, risk_model, risk_effective, "
                "risk_reason, findings_json, findings_source, cost_usd, tokens_json, "
                "result_text, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "theomarshal/yuvohub", 7, "old-commit", 1, "done",
                    "cleanup", 6, "model-x", "Low", "Low", "reason",
                    "[]", "prose", 0.42, '{"input": 1}', "report", 100.0,
                ),
            )
            conn.execute(
                "INSERT INTO reviews (repo, pr_id, source_commit, run_no, status, "
                "created_at) VALUES (?,?,?,?,?,?)",
                ("theomarshal/yuvohub", 8, "old-commit-2", 1, "failed", 101.0),
            )
            conn.commit()
            conn.close()

            database = Database(path)
            reviews = database.get_reviews("theomarshal/yuvohub", 7)
            self.assertEqual(len(reviews), 1)
            review = reviews[0]
            self.assertEqual(review.target_kind, "pr")
            self.assertEqual(review.subject_key, "pr:7")
            self.assertEqual(review.pr_id, 7)
            self.assertEqual(review.branch, "")
            self.assertEqual(review.base_branch, "")
            self.assertEqual(review.stage, "cleanup")
            self.assertEqual(review.findings_source, "prose")
            self.assertAlmostEqual(review.cost_usd, 0.42)
            self.assertEqual(review.tokens_json, '{"input": 1}')
            self.assertEqual(review.result_text, "report")
            self.assertEqual(
                [r.id for r in database.get_reviews("theomarshal/yuvohub", 8)],
                [2],
            )

    def test_old_reviews_missing_optional_columns_get_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "argus.db"
            conn = sqlite3.connect(path)
            conn.executescript(OLD_REVIEWS_SCHEMA_MINIMAL)
            conn.execute(
                "INSERT INTO reviews (repo, pr_id, source_commit, run_no, status, "
                "model, risk_effective, findings_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    "theomarshal/yuvohub", 9, "old-commit-3", 1, "done",
                    "model-x", "High", '[]', 102.0,
                ),
            )
            conn.commit()
            conn.close()

            database = Database(path)
            reviews = database.get_reviews("theomarshal/yuvohub", 9)
            self.assertEqual(len(reviews), 1)
            review = reviews[0]
            self.assertEqual(review.target_kind, "pr")
            self.assertEqual(review.subject_key, "pr:9")
            self.assertEqual(review.stage, "")
            self.assertEqual(review.findings_source, "")
            self.assertIsNone(review.cost_usd)
            self.assertEqual(review.tokens_json, "")
            self.assertEqual(review.risk_effective, "High")


if __name__ == "__main__":
    unittest.main()
