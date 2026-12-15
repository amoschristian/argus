"""Config loading compatibility for per-repo defaultBase."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from argus.config import load_config


class ConfigTest(unittest.TestCase):
    def test_repo_default_base_and_missing_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "database": "argus.db",
                        "payrollTracker": {
                            "repos": [
                                {
                                    "name": "theomarshal/yuvohub",
                                    "localPath": "~/dev/yuvohub",
                                    "defaultBase": "uat",
                                },
                                {
                                    "name": "theomarshal/legacy",
                                    "localPath": "~/dev/legacy",
                                },
                            ]
                        },
                        "review": {"promptVersion": 7},
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ARGUS_CONFIG", None)
                config = load_config(path)

            repos = {repo.name: repo for repo in config.tracker.repos}
            self.assertEqual(repos["theomarshal/yuvohub"].default_base, "uat")
            self.assertEqual(repos["theomarshal/legacy"].default_base, "")
            self.assertEqual(config.review.prompt_version, 7)


if __name__ == "__main__":
    unittest.main()
