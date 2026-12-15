"""Claude runner: config, requested model/effort, auto effort and the argv."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from argus import main, reviewer
from argus.config import (
    Config, ConfigError, Repo, ReviewSettings, TrackerSettings, load_config,
)
from argus.db import Database


def settings(**overrides) -> ReviewSettings:
    values = dict(
        model="claude-opus-5-5", timeout_seconds=60, prompt_version=7,
        runner="claude", auto_high_files=25, auto_high_lines=1500,
    )
    values.update(overrides)
    return ReviewSettings(**values)


def load(review: dict):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(json.dumps({"review": review}), encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ARGUS_CONFIG", None)
            return load_config(path).review


class ReviewConfigTest(unittest.TestCase):
    def test_old_config_without_runner_fields_loads_with_defaults(self):
        review = load({"promptVersion": 7})
        self.assertEqual(review.runner, "claude")
        self.assertEqual(review.model, "claude-opus-5-5")
        self.assertEqual(
            review.models, ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
        )
        self.assertEqual(review.auto_high_files, 25)
        self.assertEqual(review.auto_high_lines, 1500)

    def test_overrides_and_opencode_runner(self):
        review = load({"runner": "opencode", "opencodeModel": "x/y#high",
                       "autoHighFiles": 10, "autoHighLines": 0})
        self.assertEqual((review.runner, review.model), ("opencode", "x/y#high"))
        self.assertEqual((review.auto_high_files, review.auto_high_lines), (10, 0))

    def test_unknown_runner_and_model_are_clear_errors(self):
        with self.assertRaisesRegex(ConfigError, "review.runner"):
            load({"runner": "gpt"})
        with self.assertRaisesRegex(ConfigError, "review.model"):
            load({"runner": "claude", "model": "deepseek/x#high"})


class OptionsTest(unittest.TestCase):
    def test_stored_model_defaults_to_auto(self):
        self.assertEqual(reviewer.stored_model(settings()), "claude-opus-5-5#auto")
        self.assertEqual(
            reviewer.stored_model(settings(), "claude-haiku-5-5", "low"),
            "claude-haiku-5-5#low",
        )

    def test_invalid_model_or_effort_rejected(self):
        with self.assertRaises(reviewer.InvalidReviewOptions):
            reviewer.stored_model(settings(), "gpt-5", "low")
        with self.assertRaises(reviewer.InvalidReviewOptions):
            reviewer.stored_model(settings(), None, "max")

    def test_opencode_keeps_its_configured_model(self):
        opencode = settings(runner="opencode", model="x/y#high")
        self.assertEqual(reviewer.stored_model(opencode, "claude-haiku-5-5", "low"), "x/y#high")

    def test_auto_effort_threshold(self):
        s = settings()
        self.assertEqual(reviewer.resolve_effort("auto", s, 25, 100), "medium")
        self.assertEqual(reviewer.resolve_effort("auto", s, 26, 100), "high")
        self.assertEqual(reviewer.resolve_effort("auto", s, 3, 1501), "high")
        self.assertEqual(reviewer.resolve_effort("auto", settings(auto_high_files=0, auto_high_lines=0), 999, 99999), "medium")
        self.assertEqual(reviewer.resolve_effort("low", s, 999, 99999), "low")
        self.assertEqual(
            reviewer._resolve_run_model("claude-opus-5-5#auto", s, 30, 5),
            "claude-opus-5-5#high",
        )
        self.assertEqual(
            reviewer._resolve_run_model("claude-sonnet-5-5#low", s, 30, 5),
            "claude-sonnet-5-5#low",
        )


class ArgvTest(unittest.TestCase):
    def test_argv_is_read_only_and_prompt_free(self):
        argv = reviewer.build_claude_argv("/bin/claude", "claude-opus-5-5", "high")
        self.assertEqual(argv[:2], ["/bin/claude", "-p"])
        pairs = dict(zip(argv, argv[1:]))
        self.assertEqual(pairs["--model"], "claude-opus-5-5")
        self.assertEqual(pairs["--effort"], "high")
        self.assertEqual(pairs["--output-format"], "stream-json")
        self.assertIn("--verbose", argv)
        self.assertEqual(pairs["--tools"], "Read,Grep,Glob,Bash")
        self.assertEqual(pairs["--permission-mode"], "dontAsk")
        self.assertEqual(pairs["--setting-sources"], "project")
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--no-session-persistence", argv)
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertNotIn("--bare", argv)
        self.assertIn("Reviewer", pairs["--append-system-prompt"])
        self.assertEqual(json.loads(pairs["--settings"]), {"disableAllHooks": True})
        allowed = next(a for a in argv if a.startswith("--allowedTools="))[len("--allowedTools="):].split(",")
        denied = next(a for a in argv if a.startswith("--disallowedTools="))[len("--disallowedTools="):].split(",")
        self.assertIn("Bash(git diff *)", allowed)
        self.assertNotIn("Bash(git commit *)", allowed)
        for tool in ("Edit", "Write", "NotebookEdit", "Bash(git commit:*)", "Bash(git push:*)"):
            self.assertIn(tool, denied)

    def test_missing_binary_names_the_runner(self):
        with mock.patch("argus.reviewer.shutil.which", return_value=None), \
                mock.patch("argus.reviewer.Path.home", return_value=Path("/nonexistent")):
            with self.assertRaisesRegex(reviewer.ReviewError, "claude binary not found"):
                reviewer._runner_binary("claude")
            with self.assertRaisesRegex(reviewer.ReviewError, "opencode binary not found"):
                reviewer._runner_binary("opencode")

    def test_environment_strips_secrets_and_adds_local_bin(self):
        with mock.patch.dict(os.environ, {"BITBUCKET_TOKEN": "t", "ARGUS_X": "1", "PATH": "/usr/bin"}):
            env = reviewer._agent_environment()
        self.assertNotIn("BITBUCKET_TOKEN", env)
        self.assertNotIn("ARGUS_X", env)
        self.assertIn(str(Path.home() / ".local" / "bin"), env["PATH"].split(os.pathsep))


class EnqueueAndApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        repo = Repo(name="theomarshal/yuvohub", local_path=root / "repo",
                    path_patterns=("apps/payroll/",), default_base="uat")
        self.database = Database(root / "argus.db")
        self.config = Config(
            host="127.0.0.1", port=9735, database=root / "argus.db",
            tracker=TrackerSettings(
                enabled=True, repos=(repo,), interval_seconds=300, lookback_days=7,
                path_patterns=(), keywords=(), jev=False, jev_threshold=0.6),
            review=settings(),
        )
        self._old = (reviewer._database, reviewer._config, reviewer._queue,
                     reviewer._worker_task, main.config, main.database)
        reviewer._database, reviewer._config = self.database, self.config
        reviewer._queue, reviewer._worker_task = asyncio.Queue(), None
        main.config, main.database = self.config, self.database
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()
        (reviewer._database, reviewer._config, reviewer._queue,
         reviewer._worker_task, main.config, main.database) = self._old
        self._tmp.cleanup()

    def test_enqueue_stores_model_and_effort(self):
        review, _ = reviewer.enqueue("theomarshal/yuvohub", 1, "c1", False)
        self.assertEqual(review.model, "claude-opus-5-5#auto")
        review, _ = reviewer.enqueue(
            "theomarshal/yuvohub", 2, "c2", False, "claude-sonnet-5-5", "high")
        self.assertEqual(review.model, "claude-sonnet-5-5#high")
        local, _ = reviewer.enqueue_local(
            "theomarshal/yuvohub", "feature/x", "uat", "c3", False,
            "claude-haiku-5-5", "low")
        self.assertEqual(local.model, "claude-haiku-5-5#low")

    async def test_api_rejects_bad_options_and_reports_review_options(self):
        bad_effort = await self.client.post(
            "/api/local/reviews", json={"repo": "theomarshal/yuvohub", "branch": "b", "effort": "max"})
        self.assertEqual(bad_effort.status_code, 422)
        (Path(self._tmp.name) / "repo").mkdir()
        bad_model = await self.client.post(
            "/api/local/reviews", json={"repo": "theomarshal/yuvohub", "branch": "b", "model": "gpt-5"})
        self.assertEqual(bad_model.status_code, 400)
        status = (await self.client.get("/api/status")).json()["review_options"]
        self.assertEqual(status["runner"], "claude")
        self.assertEqual(status["efforts"], ["auto", "low", "medium", "high"])
        self.assertEqual(status["auto_high_files"], 25)
        self.assertEqual(status["default_model"], "claude-opus-5-5")


if __name__ == "__main__":
    unittest.main()
