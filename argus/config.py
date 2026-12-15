"""Settings for Argus, read once from config.json.

The tracker half is live in Unit 1. `review` is the placeholder for Unit 2's
self-review runner: the model, the wall-clock budget and the prompt version a
review row records so a result can be tied to the prompt that produced it.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "config.json"


@dataclass(frozen=True)
class Repo:
    """One watched Bitbucket repository and where it lives on disk."""

    name: str
    local_path: Path
    path_patterns: tuple[str, ...]
    default_base: str = ""


@dataclass(frozen=True)
class TrackerSettings:
    enabled: bool
    repos: tuple[Repo, ...]
    interval_seconds: int
    lookback_days: int
    path_patterns: tuple[str, ...]
    keywords: tuple[str, ...]
    jev: bool
    jev_threshold: float


@dataclass(frozen=True)
class ReviewSettings:
    model: str
    timeout_seconds: int
    prompt_version: int


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    database: Path
    tracker: TrackerSettings
    review: ReviewSettings


def load_config(path: str | Path | None = None) -> Config:
    config_path = Path(
        os.environ.get("ARGUS_CONFIG") or path or DEFAULT_CONFIG_PATH
    ).expanduser()
    with open(config_path, encoding="utf-8") as handle:
        raw = json.load(handle)

    server = raw.get("server", {})
    tracker = raw.get("payrollTracker", {})
    review = raw.get("review", {})

    database = Path(raw.get("database", "argus.db")).expanduser()
    if not database.is_absolute():
        database = config_path.parent / database

    # A repository may declare its own paths — payroll lives in a different
    # place in each one — and falls back to the tracker-wide list.
    default_patterns = tuple(tracker.get("pathPatterns", []))
    repos = tuple(
        Repo(
            name=entry["name"],
            local_path=Path(entry.get("localPath", "")).expanduser(),
            path_patterns=tuple(entry.get("pathPatterns") or default_patterns),
            default_base=str(entry.get("defaultBase") or ""),
        )
        for entry in tracker.get("repos", [])
    )

    return Config(
        host=str(server.get("host", "127.0.0.1")),
        port=int(server.get("port", 9735)),
        database=database,
        tracker=TrackerSettings(
            enabled=bool(tracker.get("enabled", True)),
            repos=repos,
            interval_seconds=int(tracker.get("intervalSeconds", 300)),
            lookback_days=int(tracker.get("lookbackDays", 7)),
            path_patterns=default_patterns,
            keywords=tuple(tracker.get("keywords", [])),
            jev=bool(tracker.get("jev", True)),
            jev_threshold=float(tracker.get("jevThreshold", 0.6)),
        ),
        review=ReviewSettings(
            model=str(review.get("model", "commandcode/meta/muse-ember-1.1#high")),
            timeout_seconds=int(review.get("timeoutSeconds", 1800)),
            prompt_version=int(review.get("promptVersion", 1)),
        ),
    )
