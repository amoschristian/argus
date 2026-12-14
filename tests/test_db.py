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


if __name__ == "__main__":
    unittest.main()
