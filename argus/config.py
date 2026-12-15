"""Settings for Argus, read once from config.json.

The tracker half is live in Unit 1. `review` configures the self-review runner:
which agent CLI runs it (`runner`: "claude" or "opencode"), the default model,
the wall-clock budget, the prompt version a review row records so a result can
be tied to the prompt that produced it, and (claude only) the models the UI may
pick and the size at which an "auto" effort becomes high.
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


RUNNERS = ("claude", "opencode")
EFFORTS = ("low", "medium", "high")
REQUEST_EFFORTS = ("auto",) + EFFORTS
DEFAULT_CLAUDE_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
DEFAULT_OPENCODE_MODEL = "commandcode/meta/muse-ember-1.1#high"


class ConfigError(ValueError):
    """config.json holds a value Argus cannot run with."""


@dataclass(frozen=True)
class ReviewSettings:
    # The default model for the configured runner. For opencode it carries its
    # own `#effort` suffix; for claude it is a bare id from `models`.
    model: str
    timeout_seconds: int
    prompt_version: int
    runner: str = "claude"
    # Claude: models a request may choose, and the size of a change above which
    # effort "auto" becomes high (more than N files or N changed lines; 0 turns
    # that test off).
    models: tuple[str, ...] = DEFAULT_CLAUDE_MODELS
    auto_high_files: int = 25
    auto_high_lines: int = 1500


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

    runner = str(review.get("runner", "claude")).strip().lower()
    if runner not in RUNNERS:
        raise ConfigError(
            f"review.runner must be one of {', '.join(RUNNERS)}, got {runner!r}"
        )
    models = tuple(str(m) for m in review.get("models") or DEFAULT_CLAUDE_MODELS)
    if runner == "claude":
        model = str(review.get("model") or models[0])
        if model not in models:
            raise ConfigError(
                f"review.model {model!r} is not one of review.models {list(models)}"
                " (runner is claude)"
            )
    else:
        model = str(review.get("opencodeModel") or review.get("model") or DEFAULT_OPENCODE_MODEL)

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
            model=model,
            timeout_seconds=int(review.get("timeoutSeconds", 1800)),
            prompt_version=int(review.get("promptVersion", 1)),
            runner=runner,
            models=models,
            auto_high_files=int(review.get("autoHighFiles", 25)),
            auto_high_lines=int(review.get("autoHighLines", 1500)),
        ),
    )
