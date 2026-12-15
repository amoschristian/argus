"""Reviewer enqueue behavior around local branches and PR compatibility."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from argus import reviewer
from argus.config import Config, Repo, ReviewSettings, TrackerSettings
from argus.db import Database


class EnqueueTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.repo_name = "theomarshal/yuvohub"
        repo = Repo(
            name=self.repo_name,
            local_path=root / "repo",
            path_patterns=("apps/payroll/",),
            default_base="uat",
        )
        self.database = Database(root / "argus.db")
        self.config = Config(
            host="127.0.0.1",
            port=9735,
            database=root / "argus.db",
            tracker=TrackerSettings(
                enabled=True,
                repos=(repo,),
                interval_seconds=300,
                lookback_days=7,
                path_patterns=("apps/payroll/",),
                keywords=("payroll",),
                jev=False,
                jev_threshold=0.6,
            ),
            review=ReviewSettings(
                model="test-model",
                timeout_seconds=60,
                prompt_version=7,
                runner="opencode",
            ),
        )
        self._old = (
            reviewer._database,
            reviewer._config,
            reviewer._queue,
            reviewer._worker_task,
        )
        reviewer._database = self.database
        reviewer._config = self.config
        reviewer._queue = asyncio.Queue()
        reviewer._worker_task = None

    def tearDown(self):
        (
            reviewer._database,
            reviewer._config,
            reviewer._queue,
            reviewer._worker_task,
        ) = self._old
        self._tmp.cleanup()

    def test_local_enqueue_dedupes_conflicts_and_treats_base_as_identity(self):
        branch = "feature/PAYROLL-1"
        first, created = reviewer.enqueue_local(
            self.repo_name, branch, "uat", "commit-1", False
        )
        self.assertTrue(created)
        self.assertEqual(first.target_kind, "local")
        self.assertEqual(first.subject_key, f"local:{branch}")
        self.assertEqual(first.pr_id, None)
        self.assertEqual(first.branch, branch)
        self.assertEqual(first.base_branch, "uat")
        self.assertEqual(first.run_no, 1)
        self.assertEqual(reviewer._queue.qsize(), 1)

        with self.assertRaises(reviewer.ReviewConflict):
            reviewer.enqueue_local(self.repo_name, branch, "uat", "commit-1", False)

        self.database.update_review(first.id, status="done")
        reused, created = reviewer.enqueue_local(
            self.repo_name, branch, "uat", "commit-1", False
        )
        self.assertFalse(created)
        self.assertEqual(reused.id, first.id)
        self.assertEqual(reviewer._queue.qsize(), 1)

        # Same branch and commit against a different base is a new review.
        second, created = reviewer.enqueue_local(
            self.repo_name, branch, "release", "commit-1", False
        )
        self.assertTrue(created)
        self.assertNotEqual(second.id, first.id)
        self.assertEqual(second.base_branch, "release")
        self.assertEqual(second.run_no, 2)
        self.assertEqual(reviewer._queue.qsize(), 2)

        with self.assertRaises(reviewer.ReviewConflict):
            reviewer.enqueue_local(self.repo_name, branch, "release", "commit-1", False)

    def test_pr_enqueue_behavior_is_unchanged(self):
        first, created = reviewer.enqueue(self.repo_name, 42, "commit-1", False)
        self.assertTrue(created)
        self.assertEqual(first.target_kind, "pr")
        self.assertEqual(first.subject_key, "pr:42")
        self.assertEqual(first.pr_id, 42)
        self.assertEqual(first.branch, "")
        self.assertEqual(first.base_branch, "")

        with self.assertRaises(reviewer.ReviewConflict):
            reviewer.enqueue(self.repo_name, 42, "commit-1", False)

        self.database.update_review(first.id, status="done")
        reused, created = reviewer.enqueue(self.repo_name, 42, "commit-1", False)
        self.assertFalse(created)
        self.assertEqual(reused.id, first.id)

        next_commit, created = reviewer.enqueue(
            self.repo_name, 42, "commit-2", False
        )
        self.assertTrue(created)
        self.assertNotEqual(next_commit.id, first.id)
        self.assertEqual(next_commit.run_no, 1)


if __name__ == "__main__":
    unittest.main()
