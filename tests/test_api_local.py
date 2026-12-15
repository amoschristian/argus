"""Local branch API routes, without a model, network or running worker."""

import asyncio
import json
import logging
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import httpx

from argus import main, reviewer
from argus.config import Config, Repo, ReviewSettings, TrackerSettings
from argus.db import Database

logging.getLogger("asyncio").setLevel(logging.WARNING)


def git(path: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


@unittest.skipUnless(shutil.which("git"), "git is not available")
class LocalApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.repo_path = root / "repo"
        self.repo_path.mkdir()
        git(self.repo_path, "init")
        git(self.repo_path, "config", "user.email", "argus@example.test")
        git(self.repo_path, "config", "user.name", "Argus Test")
        (self.repo_path / "base.txt").write_text("base\n", encoding="utf-8")
        git(self.repo_path, "add", "base.txt")
        git(self.repo_path, "commit", "-m", "base commit")
        self.main_branch = git(
            self.repo_path, "symbolic-ref", "--short", "HEAD"
        ).strip()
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
                model="test-model", timeout_seconds=60, prompt_version=7,
                runner="opencode",
            ),
        )
        self._old_main = (main.config, main.database)
        self._old_reviewer = (
            reviewer._database,
            reviewer._config,
            reviewer._queue,
            reviewer._worker_task,
        )
        main.config = self.config
        main.database = self.database
        reviewer._database = self.database
        reviewer._config = self.config
        reviewer._queue = asyncio.Queue()
        reviewer._worker_task = None
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        main.config, main.database = self._old_main
        (
            reviewer._database,
            reviewer._config,
            reviewer._queue,
            reviewer._worker_task,
        ) = self._old_reviewer
        self._tmp.cleanup()

    async def test_branches_lists_local_branches_sorted_and_absent_from_prs(self):
        response = await self.client.get("/api/local/branches")
        self.assertEqual(response.status_code, 200)
        items = response.json()
        self.assertEqual(
            [item["branch"] for item in items],
            sorted([self.main_branch, "feature/PAYROLL-1"]),
        )
        feature = next(item for item in items if item["branch"] == "feature/PAYROLL-1")
        self.assertEqual(feature["target_kind"], "local")
        self.assertEqual(feature["subject_key"], "local:feature/PAYROLL-1")
        self.assertEqual(feature["repo"], self.repo_name)
        self.assertEqual(feature["base_branch"], "uat")
        self.assertEqual(feature["default_base"], "uat")
        self.assertEqual(feature["head_commit"], self.feature_commit)
        self.assertEqual(feature["commit_subject"], "PAYROLL-1: change")
        self.assertTrue(feature["current"])
        self.assertTrue(feature["updated_on"])
        self.assertEqual(feature["review_status"], "none")
        self.assertIsNone(feature["review_stage"])
        self.assertIsNone(feature["risk_effective"])
        self.assertEqual(feature["findings_count"], 0)
        self.assertEqual(feature["critical_count"], 0)
        self.assertEqual(feature["major_count"], 0)
        self.assertIsNone(feature["reviewed_at"])
        self.assertFalse(feature["stale"])
        self.assertIsNone(feature["latest_review_id"])

        prs = await self.client.get("/api/prs")
        self.assertEqual(prs.status_code, 200)
        self.assertEqual(prs.json(), [])

    async def test_queue_detail_status_and_stale_transition(self):
        response = await self.client.post(
            "/api/local/reviews",
            json={"repo": self.repo_name, "branch": "feature/PAYROLL-1"},
        )
        self.assertEqual(response.status_code, 202)
        body = response.json()
        review_id = body["review_id"]
        self.assertEqual(body["status"], "queued")

        duplicate = await self.client.post(
            "/api/local/reviews",
            json={
                "repo": self.repo_name,
                "branch": "feature/PAYROLL-1",
                "base": "uat",
            },
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json(), {"error": "review already running"})

        listed = await self.client.get("/api/local/branches")
        feature = next(
            item
            for item in listed.json()
            if item["branch"] == "feature/PAYROLL-1"
        )
        self.assertEqual(feature["review_status"], "queued")
        self.assertEqual(feature["latest_review_id"], review_id)

        detail = await self.client.get(
            "/api/local/branch",
            params={"repo": self.repo_name, "branch": "feature/PAYROLL-1"},
        )
        self.assertEqual(detail.status_code, 200)
        detail_body = detail.json()
        self.assertEqual(detail_body["source_commit"], self.feature_commit)
        self.assertEqual(detail_body["commit_subject"], "PAYROLL-1: change")
        self.assertEqual(detail_body["source_branch"], "feature/PAYROLL-1")
        self.assertEqual(detail_body["destination_branch"], "uat")
        self.assertEqual(detail_body["review_status"], "queued")
        self.assertEqual(len(detail_body["reviews"]), 1)
        self.assertEqual(detail_body["reviews"][0]["target_kind"], "local")
        self.assertEqual(
            detail_body["reviews"][0]["subject_key"], "local:feature/PAYROLL-1"
        )
        latest = detail_body["latest_review"]
        assert latest is not None
        self.assertEqual(latest["id"], review_id)
        self.assertEqual(latest["target_kind"], "local")
        self.assertIsNone(latest["pr_id"])
        self.assertEqual(latest["branch"], "feature/PAYROLL-1")
        self.assertEqual(latest["base_branch"], "uat")

        by_id = await self.client.get(f"/api/reviews/{review_id}")
        self.assertEqual(by_id.status_code, 200)
        self.assertEqual(by_id.json()["subject_key"], "local:feature/PAYROLL-1")

        # Simulate the run finishing, then the branch moving on.
        self.database.update_review(
            review_id,
            status="done",
            risk_effective="High",
            findings_json=json.dumps(
                [{"severity": "Security"}, {"severity": "Major"}]
            ),
            finished_at=1234.0,
        )
        done = await self.client.get("/api/local/branches")
        feature = next(
            item for item in done.json() if item["branch"] == "feature/PAYROLL-1"
        )
        self.assertEqual(feature["review_status"], "done")
        self.assertEqual(feature["risk_effective"], "High")
        self.assertEqual(feature["findings_count"], 2)
        self.assertEqual(feature["critical_count"], 1)
        self.assertEqual(feature["major_count"], 1)
        self.assertEqual(feature["reviewed_at"], 1234.0)
        self.assertFalse(feature["stale"])

        (self.repo_path / "later.txt").write_text("later\n", encoding="utf-8")
        git(self.repo_path, "add", "later.txt")
        git(self.repo_path, "commit", "-m", "later change")
        new_head = git(self.repo_path, "rev-parse", "HEAD").strip()

        after = await self.client.get("/api/local/branches")
        feature = next(
            item for item in after.json() if item["branch"] == "feature/PAYROLL-1"
        )
        self.assertEqual(feature["head_commit"], new_head)
        self.assertEqual(feature["review_status"], "none")
        self.assertTrue(feature["stale"])
        self.assertEqual(feature["latest_review_id"], review_id)

        stale_detail = await self.client.get(
            "/api/local/branch",
            params={"repo": self.repo_name, "branch": "feature/PAYROLL-1"},
        )
        stale_body = stale_detail.json()
        self.assertEqual(stale_body["source_commit"], new_head)
        self.assertTrue(stale_body["stale"])
        self.assertEqual(stale_body["latest_review"]["id"], review_id)

    async def test_post_base_override_and_validation_errors(self):
        missing_repo = await self.client.post(
            "/api/local/reviews",
            json={"repo": "nope/nope", "branch": "main"},
        )
        self.assertEqual(missing_repo.status_code, 404)

        missing_branch = await self.client.post(
            "/api/local/reviews",
            json={"repo": self.repo_name, "branch": "does-not-exist"},
        )
        self.assertEqual(missing_branch.status_code, 404)

        bad_base = await self.client.post(
            "/api/local/reviews",
            json={
                "repo": self.repo_name,
                "branch": "feature/PAYROLL-1",
                "base": "-bad",
            },
        )
        self.assertEqual(bad_base.status_code, 400)

        with_base = await self.client.post(
            "/api/local/reviews",
            json={
                "repo": self.repo_name,
                "branch": "feature/PAYROLL-1",
                "base": "release",
            },
        )
        self.assertEqual(with_base.status_code, 202)
        review_id = with_base.json()["review_id"]
        review = self.database.get_review(review_id)
        assert review is not None
        self.assertEqual(review.base_branch, "release")

        detail = await self.client.get(
            "/api/local/branch",
            params={"repo": self.repo_name, "branch": "feature/PAYROLL-1"},
        )
        body = detail.json()
        self.assertEqual(body["base_branch"], "release")
        self.assertEqual(body["destination_branch"], "release")
        self.assertEqual(body["default_base"], "uat")

        unknown_branch_detail = await self.client.get(
            "/api/local/branch",
            params={"repo": self.repo_name, "branch": "does-not-exist"},
        )
        self.assertEqual(unknown_branch_detail.status_code, 404)
        unknown_repo_detail = await self.client.get(
            "/api/local/branch",
            params={"repo": "nope/nope", "branch": "main"},
        )
        self.assertEqual(unknown_repo_detail.status_code, 404)


if __name__ == "__main__":
    unittest.main()
