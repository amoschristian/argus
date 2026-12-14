"""The inspect cache: a cached verdict is only reused when its row exists."""

import tempfile
import unittest
from pathlib import Path

from argus.config import Repo, TrackerSettings
from argus.db import Database
from argus.tracker import Tracker

REPO = Repo(
    name="theomarshal/yuvohub",
    local_path=Path("/tmp"),
    path_patterns=("apps/payroll/",),
)


def settings() -> TrackerSettings:
    return TrackerSettings(
        enabled=True,
        repos=(REPO,),
        interval_seconds=300,
        lookback_days=7,
        path_patterns=("apps/payroll/",),
        keywords=("payroll",),
        jev=False,
        jev_threshold=0.6,
    )


def pull_request(author: str = "Ada Lovelace", draft: bool = False) -> dict:
    return {
        "id": 12056,
        "title": "PRODUCT-1: tidy up",
        "description": "",
        "state": "OPEN",
        "draft": draft,
        "updated_on": "2026-01-01T00:00:00+00:00",
        "author": {"display_name": author},
        "source": {"branch": {"name": "PRODUCT-1"}, "commit": {"hash": "abc123"}},
        "destination": {"branch": {"name": "release"}},
        "links": {"html": {"href": "https://example.test/12056"}},
        "_repo": REPO.name,
    }


def insert_row(database: Database, pr_id: int = 12056) -> None:
    database.upsert_pull_request(
        repo=REPO.name,
        pr_id=pr_id,
        title="PRODUCT-1: old title",
        author="Ada Lovelace",
        state="OPEN",
        source_branch="PRODUCT-1",
        destination_branch="release",
        url="https://example.test/12056",
        source_commit="abc123",
        updated_on="2025-12-31T00:00:00+00:00",
        file_count=1,
        matched_paths=["apps/payroll/x.py"],
        matched_terms=[],
        reason="path",
        jev_payroll=None,
        payroll=True,
        draft=True,
    )


class StubResponse:
    def __init__(self, body: dict):
        self._body = body

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._body


class StubClient:
    """Just enough of httpx.AsyncClient for the diffstat endpoint."""

    def __init__(self, paths: list[str]):
        self.paths = paths
        self.calls = 0

    async def get(self, url: str, params=None) -> StubResponse:
        self.calls += 1
        return StubResponse(
            {"values": [{"new": {"path": path}} for path in self.paths]}
        )


class InspectCacheTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.database = Database(Path(self._tmp.name) / "argus.db")
        self.tracker = Tracker(settings(), self.database)

    def tearDown(self):
        self._tmp.cleanup()

    async def test_cached_verdict_without_a_row_falls_through(self):
        # The old code stored rejected verdicts but no row, so this is exactly
        # what a previously-rejected open PR looks like.
        self.database.record_payroll_check(
            repo=REPO.name,
            pr_id=12056,
            source_commit="abc123",
            payroll=False,
            jev_payroll=None,
        )
        self.assertIsNone(self.database.get_pull_request(REPO.name, 12056))

        client = StubClient(["apps/attendance/roster.py"])
        changed = await self.tracker._inspect(client, REPO, pull_request(), settings())

        self.assertTrue(changed)
        self.assertEqual(client.calls, 1)
        pr = self.database.get_pull_request(REPO.name, 12056)
        assert pr is not None
        self.assertFalse(pr.payroll)
        self.assertFalse(pr.draft)
        self.assertEqual(pr.file_count, 1)
        self.assertEqual(pr.matched_paths, [])
        self.assertEqual(pr.reason, "")

    async def test_cached_verdict_with_a_row_short_circuits(self):
        insert_row(self.database)
        self.database.record_payroll_check(
            repo=REPO.name,
            pr_id=12056,
            source_commit="abc123",
            payroll=True,
            jev_payroll=None,
        )

        client = StubClient(["apps/payroll/x.py"])
        changed = await self.tracker._inspect(
            client, REPO, pull_request(author="Grace Hopper"), settings()
        )

        self.assertFalse(changed)
        self.assertEqual(client.calls, 0)
        pr = self.database.get_pull_request(REPO.name, 12056)
        assert pr is not None
        self.assertEqual(pr.author, "Grace Hopper")
        self.assertTrue(pr.payroll)
        self.assertFalse(pr.draft)


if __name__ == "__main__":
    unittest.main()
