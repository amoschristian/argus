"""Local branch run through the reviewer worker, with the agent stubbed out."""

import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from argus import reviewer
from argus.config import Config, Repo, ReviewSettings, TrackerSettings
from argus.db import Database


def git(path: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


CLEAN_REPORT = (
    "Self-review: no Security, Critical or Major findings\n\n```json\n"
    + json.dumps(
        {
            "reviewed_sha": "abc123",
            "risk": "Low",
            "risk_reason": "Change is small and covered",
            "uat": [],
            "findings": [],
            "ticket_gaps": [],
            "tests": "not run - read-only review",
            "not_verified": "",
        }
    )
    + "\n```\n"
)


@unittest.skipUnless(shutil.which("git"), "git is not available")
class LocalRunTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.origin = root / "origin.git"
        self.origin.mkdir()
        git(self.origin, "init", "--bare")

        self.repo_path = root / "repo"
        self.repo_path.mkdir()
        git(self.repo_path, "init")
        git(self.repo_path, "config", "user.email", "argus@example.test")
        git(self.repo_path, "config", "user.name", "Argus Test")
        git(self.repo_path, "remote", "add", "origin", str(self.origin))
        git(self.repo_path, "checkout", "-b", "uat")
        (self.repo_path / "base.txt").write_text("base\n", encoding="utf-8")
        git(self.repo_path, "add", "base.txt")
        git(self.repo_path, "commit", "-m", "base commit")
        git(self.repo_path, "push", "origin", "uat")
        git(self.repo_path, "checkout", "-b", "feature/PAYROLL-1")
        (self.repo_path / "change.txt").write_text("change\n", encoding="utf-8")
        git(self.repo_path, "add", "change.txt")
        git(self.repo_path, "commit", "-m", "PAYROLL-1: change")
        self.feature_commit = git(self.repo_path, "rev-parse", "HEAD").strip()

        self.repo_name = "theomarshal/yuvohub"
        repo = Repo(
            name=self.repo_name,
            local_path=self.repo_path,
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
                model="test-model", timeout_seconds=60, prompt_version=7
            ),
        )
        self._old = (
            reviewer._database,
            reviewer._config,
            reviewer._queue,
            reviewer._worker_task,
            reviewer._run_agent,
            reviewer.running_review,
            reviewer.REVIEW_TMP_ROOT,
        )
        reviewer._database = self.database
        reviewer._config = self.config
        reviewer._queue = asyncio.Queue()
        reviewer._worker_task = None
        reviewer.running_review = None
        reviewer.REVIEW_TMP_ROOT = root / "reviews"

    async def asyncTearDown(self):
        (
            reviewer._database,
            reviewer._config,
            reviewer._queue,
            reviewer._worker_task,
            reviewer._run_agent,
            reviewer.running_review,
            reviewer.REVIEW_TMP_ROOT,
        ) = self._old
        self._tmp.cleanup()

    async def test_local_run_reviews_committed_branch_only_and_cleans_up(self):
        # An uncommitted file in the user's clone must not be reviewed or touched.
        (self.repo_path / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")

        review = self.database.create_review(
            repo=self.repo_name,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit=self.feature_commit,
            model="test-model",
            prompt_version=7,
        )
        captured = {}

        async def fake_agent(worktree: Path, prompt: str, timeout: int):
            captured["worktree"] = worktree
            captured["prompt"] = prompt
            captured["head"] = git(worktree, "rev-parse", "HEAD").strip()
            captured["has_change"] = (worktree / "change.txt").is_file()
            captured["has_uncommitted"] = (worktree / "uncommitted.txt").exists()
            return 0, CLEAN_REPORT, ""

        reviewer._run_agent = fake_agent
        await reviewer._run_job(review.id)

        done = self.database.get_review(review.id)
        assert done is not None
        self.assertEqual(done.status, "done")
        self.assertEqual(done.risk_effective, "Low")
        self.assertEqual(captured["head"], self.feature_commit)
        self.assertTrue(captured["has_change"])
        self.assertFalse(captured["has_uncommitted"])
        prompt = captured["prompt"]
        self.assertIn("## Local branch", prompt)
        self.assertNotIn("## Pull request", prompt)
        self.assertIn("origin/uat has already been fetched", prompt)
        self.assertIn("uncommitted working-tree changes\n  are NOT part of this review", prompt)
        self.assertFalse(captured["worktree"].exists())
        self.assertIsNone(reviewer.running_review)
        self.assertTrue((self.repo_path / "uncommitted.txt").is_file())

    async def test_auto_effort_is_resolved_on_the_row_before_the_agent_runs(self):
        review = self.database.create_review(
            repo=self.repo_name,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit=self.feature_commit,
            model="claude-opus-5-5#auto",
            prompt_version=7,
        )
        seen = {}

        async def fake_agent(worktree: Path, prompt: str, timeout: int):
            row = self.database.get_review(review.id)
            seen["model"] = row.model
            seen["live"] = reviewer.running_review["model"]
            return 0, CLEAN_REPORT, ""

        reviewer._run_agent = fake_agent
        await reviewer._run_job(review.id)
        self.assertEqual(seen, {"model": "claude-opus-5-5#medium",
                                "live": "claude-opus-5-5#medium"})
        self.assertEqual(self.database.get_review(review.id).model, "claude-opus-5-5#medium")

    async def test_local_run_failure_closes_row_and_cleans_up(self):
        review = self.database.create_review(
            repo=self.repo_name,
            target_kind="local",
            branch="feature/PAYROLL-1",
            base_branch="uat",
            source_commit=self.feature_commit,
            model="test-model",
            prompt_version=7,
        )
        captured = {}

        async def failing_agent(worktree: Path, prompt: str, timeout: int):
            captured["worktree"] = worktree
            return 1, "", "boom"

        reviewer._run_agent = failing_agent
        await reviewer._run_job(review.id)

        failed = self.database.get_review(review.id)
        assert failed is not None
        self.assertEqual(failed.status, "failed")
        self.assertIn("boom", failed.error)
        self.assertFalse(captured["worktree"].exists())
        self.assertIsNone(reviewer.running_review)


if __name__ == "__main__":
    unittest.main()
