"""Local git branch scanning and ref resolution, using a temporary repo."""

import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from argus import local
from argus.config import Repo


def git(path: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


@unittest.skipUnless(shutil.which("git"), "git is not available")
class LocalGitTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "repo"
        self.path.mkdir()
        git(self.path, "init")
        git(self.path, "config", "user.email", "argus@example.test")
        git(self.path, "config", "user.name", "Argus Test")
        (self.path / "base.txt").write_text("base\n", encoding="utf-8")
        git(self.path, "add", "base.txt")
        git(self.path, "commit", "-m", "base commit")
        self.main_branch = git(self.path, "symbolic-ref", "--short", "HEAD").strip()
        self.main_commit = git(self.path, "rev-parse", "HEAD").strip()

        git(self.path, "checkout", "-b", "feature/PAYROLL-1")
        (self.path / "change.txt").write_text("change\n", encoding="utf-8")
        git(self.path, "add", "change.txt")
        git(self.path, "commit", "-m", "PAYROLL-1: change")
        self.feature_commit = git(self.path, "rev-parse", "HEAD").strip()

        self.repo = Repo(
            name="theomarshal/yuvohub",
            local_path=self.path,
            path_patterns=("apps/payroll/",),
            default_base="uat",
        )
        self.missing = Repo(
            name="theomarshal/missing",
            local_path=self.root / "does-not-exist",
            path_patterns=(),
            default_base="",
        )

    def tearDown(self):
        self._tmp.cleanup()

    async def test_scan_lists_branches_with_current_marker_and_slash_name(self):
        with self.assertLogs("argus.local", level="WARNING") as logs:
            branches = await local.list_branches([self.repo, self.missing])

        by_name = {item["branch"]: item for item in branches}
        self.assertEqual(sorted(by_name), sorted([self.main_branch, "feature/PAYROLL-1"]))
        self.assertEqual([item["branch"] for item in branches], sorted(by_name))
        self.assertTrue(by_name["feature/PAYROLL-1"]["current"])
        self.assertFalse(by_name[self.main_branch]["current"])
        self.assertEqual(by_name["feature/PAYROLL-1"]["head_commit"], self.feature_commit)
        self.assertEqual(by_name[self.main_branch]["head_commit"], self.main_commit)
        self.assertEqual(
            by_name["feature/PAYROLL-1"]["commit_subject"], "PAYROLL-1: change"
        )
        self.assertEqual(by_name[self.main_branch]["commit_subject"], "base commit")
        for item in branches:
            self.assertEqual(item["repo"], self.repo.name)
            self.assertEqual(item["default_base"], "uat")
            datetime.fromisoformat(item["updated_on"])
        self.assertTrue(any("missing local path" in line for line in logs.output))

    async def test_missing_path_alone_returns_empty_list(self):
        with self.assertLogs("argus.local", level="WARNING"):
            self.assertEqual(await local.list_branches([self.missing]), [])

    async def test_resolve_branch_returns_commit_and_rejects_bad_refs(self):
        commit = await local.resolve_branch(self.path, "feature/PAYROLL-1")
        self.assertEqual(commit, self.feature_commit)

        with self.assertRaises(local.BranchNotFound):
            await local.resolve_branch(self.path, "no-such-branch")
        for bad in ("", "-option", "bad..ref", "has space"):
            with self.assertRaises(local.InvalidRef):
                await local.resolve_branch(self.path, bad)

    async def test_validate_ref_accepts_normal_branch_names(self):
        for ref in ("feature/PAYROLL-1", "uat", "release/2026.01", "bugfix_123"):
            self.assertEqual(local.validate_ref(ref), ref)

    async def test_validate_ref_rejects_refspec_option_and_invalid_values(self):
        invalid = (
            "",
            "-option",
            "--upload-pack=touch",
            "has space",
            "tab\tref",
            "ctrl\x01ref",
            "bad\x7fref",
            "bad..ref",
            "foo:bar",
            "foo~1",
            "foo^",
            "foo?",
            "foo*",
            "foo[bar",
            "foo\\bar",
            "bad@{upstream}",
            "/leading",
            "trailing/",
            "double//slash",
            "foo.lock",
            "foo/bar.lock",
            "foo.",
            "foo/bar.",
            ".hidden",
            "foo/.hidden",
            "foo/./bar",
            "foo/../bar",
        )
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(local.InvalidRef):
                    local.validate_ref(value, "branch")
        with self.assertRaises(local.InvalidRef):
            await local.resolve_branch(self.path, "foo:bar")

    async def test_get_branch_returns_entry_or_none(self):
        info = await local.get_branch(self.repo, "feature/PAYROLL-1")
        assert info is not None
        self.assertEqual(info["head_commit"], self.feature_commit)
        self.assertTrue(info["current"])
        self.assertIsNone(await local.get_branch(self.repo, "missing"))
        self.assertIsNone(await local.get_branch(self.missing, "main"))


if __name__ == "__main__":
    unittest.main()
