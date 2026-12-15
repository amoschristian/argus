"""SQLite storage for Argus: tracked pull requests, payroll verdicts, review runs.

One connection is shared for the life of the process. All access happens on the
event loop today; `check_same_thread` is off so Unit 2's runner — which waits on
subprocesses and may learn a review's outcome from a worker — does not trip the
guard.
"""

import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).resolve().parent.parent / "argus.db"

_REVIEWS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    repo TEXT NOT NULL,
    target_kind TEXT NOT NULL DEFAULT 'pr',
    subject_key TEXT NOT NULL DEFAULT '',
    pr_id INTEGER,
    branch TEXT NOT NULL DEFAULT '',
    base_branch TEXT NOT NULL DEFAULT '',
    source_commit TEXT NOT NULL DEFAULT '',
    run_no INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT '',
    prompt_version INTEGER,
    model TEXT NOT NULL DEFAULT '',
    started_at REAL,
    finished_at REAL,
    duration_sec REAL,
    risk_model TEXT NOT NULL DEFAULT '',
    risk_effective TEXT NOT NULL DEFAULT '',
    risk_reason TEXT NOT NULL DEFAULT '',
    uat_json TEXT NOT NULL DEFAULT '',
    findings_json TEXT NOT NULL DEFAULT '',
    findings_source TEXT NOT NULL DEFAULT '',
    ticket_gaps_json TEXT NOT NULL DEFAULT '',
    tests TEXT NOT NULL DEFAULT '',
    not_verified TEXT NOT NULL DEFAULT '',
    cost_usd REAL,
    tokens_json TEXT NOT NULL DEFAULT '',
    result_text TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    UNIQUE(repo, target_kind, subject_key, source_commit, run_no),
    CHECK (
        (target_kind = 'pr' AND pr_id IS NOT NULL AND subject_key <> '')
        OR
        (target_kind = 'local' AND pr_id IS NULL AND branch <> ''
            AND base_branch <> '' AND subject_key <> '')
    )
);
"""

_REVIEW_COLUMN_DEFAULTS = {
    "id": "NULL",
    "repo": "''",
    "target_kind": "'pr'",
    "subject_key": "''",
    "pr_id": "NULL",
    "branch": "''",
    "base_branch": "''",
    "source_commit": "''",
    "run_no": "1",
    "status": "'queued'",
    "stage": "''",
    "prompt_version": "NULL",
    "model": "''",
    "started_at": "NULL",
    "finished_at": "NULL",
    "duration_sec": "NULL",
    "risk_model": "''",
    "risk_effective": "''",
    "risk_reason": "''",
    "uat_json": "''",
    "findings_json": "''",
    "findings_source": "''",
    "ticket_gaps_json": "''",
    "tests": "''",
    "not_verified": "''",
    "cost_usd": "NULL",
    "tokens_json": "''",
    "result_text": "''",
    "error": "''",
    "created_at": "0",
}


@dataclass
class PullRequest:
    """One open pull request the tracker saw, and why it judged it payroll."""

    id: int
    repo: str
    pr_id: int
    title: str
    author: str
    state: str
    payroll: bool  # False rows are kept so the board can show every open PR
    draft: bool
    source_branch: str
    destination_branch: str
    source_commit: str
    url: str
    updated_on: str
    file_count: int
    matched_paths: list[str]
    matched_terms: list[str]
    reason: str  # "path" (rule), "summary" (rule) or "jev" (model)
    jev_payroll: float | None
    created_at: float


@dataclass
class PayrollCheck:
    """The verdict for one source commit, so it is never judged twice."""

    repo: str
    pr_id: int
    source_commit: str
    payroll: bool
    jev_payroll: float | None
    checked_at: float


@dataclass
class Review:
    """One self-review run. Written by Unit 2, read by the board."""

    id: int
    repo: str
    target_kind: str
    subject_key: str
    pr_id: int | None
    branch: str
    base_branch: str
    source_commit: str
    run_no: int
    status: str
    stage: str
    prompt_version: int | None
    model: str
    started_at: float | None
    finished_at: float | None
    duration_sec: float | None
    risk_model: str
    risk_effective: str
    risk_reason: str
    uat_json: str
    findings_json: str
    findings_source: str
    ticket_gaps_json: str
    tests: str
    not_verified: str
    cost_usd: float | None  # NULL = the run's cost was never recorded
    tokens_json: str
    result_text: str
    error: str
    created_at: float


class Database:
    def __init__(self, path: str | Path = DB_PATH):
        self._path = str(path)
        self._conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self._path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema()
        return self._conn

    def _init_schema(self) -> None:
        assert self._conn is not None
        self._conn.executescript(
            """
            -- Every open pull request the tracker has seen, with the payroll
            -- verdict. Merged and declined rows stay: the board reads OPEN
            -- only, the row is the record.
            CREATE TABLE IF NOT EXISTS pull_requests (
                id INTEGER PRIMARY KEY,
                repo TEXT NOT NULL,
                pr_id INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                payroll INTEGER NOT NULL DEFAULT 0,
                draft INTEGER NOT NULL DEFAULT 0,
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
            CREATE INDEX IF NOT EXISTS idx_pull_requests_state
                ON pull_requests(state, updated_on);

            -- Every pull request judged, including the rejected ones. Without
            -- this the same non-payroll PR would be diffed and asked about on
            -- every poll. Keyed by commit: a new commit re-opens the question.
            CREATE TABLE IF NOT EXISTS payroll_checks (
                repo TEXT NOT NULL,
                pr_id INTEGER NOT NULL,
                source_commit TEXT NOT NULL DEFAULT '',
                payroll INTEGER NOT NULL DEFAULT 0,
                jev_payroll REAL,
                checked_at REAL NOT NULL,
                PRIMARY KEY (repo, pr_id, source_commit)
            );

            -- Self-review runs. A review's source_commit is what makes it stale
            -- once the target moves on. `reviews` holds both PR and local
            -- branch runs, discriminated by target_kind and subject_key.
            """
            + _REVIEWS_TABLE_SQL
            + """
            """
        )
        # The stage lands after Unit 1, so an existing dev database needs the
        # column added in place rather than recreated. findings_source lands
        # with prompt v2 for the same reason, and the usage columns with the
        # cost capture. Historical runs keep cost_usd NULL: unknown, not free.
        columns = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(reviews)")
        }
        if "target_kind" not in columns:
            self._rebuild_reviews_for_targets(columns)
            columns = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(reviews)")
            }
        if "stage" not in columns:
            self._conn.execute(
                "ALTER TABLE reviews ADD COLUMN stage TEXT NOT NULL DEFAULT ''"
            )
        if "findings_source" not in columns:
            self._conn.execute(
                "ALTER TABLE reviews ADD COLUMN findings_source TEXT NOT NULL DEFAULT ''"
            )
        if "cost_usd" not in columns:
            self._conn.execute("ALTER TABLE reviews ADD COLUMN cost_usd REAL")
        if "tokens_json" not in columns:
            self._conn.execute(
                "ALTER TABLE reviews ADD COLUMN tokens_json TEXT NOT NULL DEFAULT ''"
            )
        # The all-PRs board lands after the payroll-only one, so both flags are
        # added in place. Every pre-existing row got there by being judged
        # payroll, and drafts were never stored, so payroll backfills to 1 and
        # draft keeps its 0 default.
        pr_columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(pull_requests)")
        }
        if "payroll" not in pr_columns:
            self._conn.execute(
                "ALTER TABLE pull_requests ADD COLUMN payroll INTEGER NOT NULL DEFAULT 0"
            )
            self._conn.execute("UPDATE pull_requests SET payroll=1")
        if "draft" not in pr_columns:
            self._conn.execute(
                "ALTER TABLE pull_requests ADD COLUMN draft INTEGER NOT NULL DEFAULT 0"
            )
        self._conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_reviews_lookup
                ON reviews(repo, target_kind, pr_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_reviews_local_lookup
                ON reviews(repo, target_kind, branch, created_at DESC);
            """
        )
        self._conn.commit()

    def _rebuild_reviews_for_targets(self, old_columns: set[str]) -> None:
        """Rebuild a pre-target reviews table without losing any rows.

        Old rows are all PR reviews: target_kind='pr', subject_key='pr:<id>',
        branch/base_branch empty. Columns that old tables may not have yet
        (stage, findings_source, cost_usd, tokens_json, ...) are filled with
        their defaults.
        """
        assert self._conn is not None
        new_columns = list(_REVIEW_COLUMN_DEFAULTS)
        select_exprs = []
        for name in new_columns:
            if name == "target_kind":
                select_exprs.append("'pr'")
            elif name == "subject_key":
                if "subject_key" in old_columns:
                    select_exprs.append('"subject_key"')
                elif "pr_id" in old_columns:
                    select_exprs.append(
                        "CASE WHEN \"pr_id\" IS NULL THEN '' ELSE 'pr:' || \"pr_id\" END"
                    )
                else:
                    select_exprs.append("''")
            elif name in old_columns:
                select_exprs.append(f'"{name}"')
            else:
                select_exprs.append(_REVIEW_COLUMN_DEFAULTS[name])
        column_list = ", ".join(f'"{name}"' for name in new_columns)
        select_list = ", ".join(select_exprs)
        self._conn.execute("BEGIN")
        try:
            self._conn.execute("ALTER TABLE reviews RENAME TO reviews_old")
            self._conn.execute(_REVIEWS_TABLE_SQL)
            self._conn.execute(
                f"INSERT INTO reviews ({column_list}) SELECT {select_list} FROM reviews_old"
            )
            self._conn.execute("DROP TABLE reviews_old")
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    # ── Pull requests ──────────────────────────────────────────────

    def _row_to_pull_request(self, row: sqlite3.Row) -> PullRequest:
        return PullRequest(
            id=row["id"],
            repo=row["repo"],
            pr_id=row["pr_id"],
            title=row["title"],
            author=row["author"],
            state=row["state"],
            payroll=bool(row["payroll"]),
            draft=bool(row["draft"]),
            source_branch=row["source_branch"],
            destination_branch=row["destination_branch"],
            source_commit=row["source_commit"],
            url=row["url"],
            updated_on=row["updated_on"],
            file_count=row["file_count"],
            matched_paths=json.loads(row["matched_paths"] or "[]"),
            matched_terms=json.loads(row["matched_terms"] or "[]"),
            reason=row["reason"],
            jev_payroll=row["jev_payroll"],
            created_at=row["created_at"],
        )

    def get_pull_requests(
        self,
        limit: int = 200,
        *,
        payroll_only: bool = True,
        include_drafts: bool = False,
    ) -> list[PullRequest]:
        """Open work, newest first.

        The defaults are the Birdeye contract — payroll, non-draft only. The
        board asks for everything with both switches off.
        """
        clauses = ["state='OPEN'"]
        if payroll_only:
            clauses.append("payroll=1")
        if not include_drafts:
            clauses.append("draft=0")
        conn = self._connect()
        rows = conn.execute(
            f"SELECT * FROM pull_requests WHERE {' AND '.join(clauses)} "
            "ORDER BY updated_on DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [self._row_to_pull_request(row) for row in rows]

    def count_open(self) -> int:
        """Open payroll pull requests — the same set the default API returns."""
        row = self._connect().execute(
            "SELECT COUNT(*) AS count FROM pull_requests "
            "WHERE state='OPEN' AND payroll=1 AND draft=0"
        ).fetchone()
        return int(row["count"]) if row else 0

    def get_pull_request(self, repo: str, pr_id: int) -> PullRequest | None:
        row = self._connect().execute(
            "SELECT * FROM pull_requests WHERE repo=? AND pr_id=?", (repo, pr_id)
        ).fetchone()
        return self._row_to_pull_request(row) if row else None

    def upsert_pull_request(
        self,
        *,
        repo: str,
        pr_id: int,
        title: str,
        author: str,
        state: str,
        source_branch: str,
        destination_branch: str,
        url: str,
        source_commit: str,
        updated_on: str,
        file_count: int,
        matched_paths: list[str],
        matched_terms: list[str],
        reason: str,
        jev_payroll: float | None,
        payroll: bool,
        draft: bool,
    ) -> bool:
        """Insert or refresh an open pull request. True when the code changed."""
        conn = self._connect()
        existing = conn.execute(
            "SELECT source_commit FROM pull_requests WHERE repo=? AND pr_id=?",
            (repo, pr_id),
        ).fetchone()
        paths = json.dumps(matched_paths)
        terms = json.dumps(matched_terms)
        if existing is None:
            conn.execute(
                "INSERT INTO pull_requests (repo, pr_id, title, author, state, "
                "payroll, draft, source_branch, destination_branch, url, source_commit, "
                "updated_on, file_count, matched_paths, matched_terms, reason, "
                "jev_payroll, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    repo, pr_id, title, author, state, 1 if payroll else 0,
                    1 if draft else 0, source_branch, destination_branch, url,
                    source_commit, updated_on, file_count, paths, terms, reason,
                    jev_payroll, time.time(),
                ),
            )
            conn.commit()
            return True

        conn.execute(
            "UPDATE pull_requests SET title=?, author=?, state=?, payroll=?, draft=?, "
            "source_branch=?, destination_branch=?, url=?, source_commit=?, updated_on=?, "
            "file_count=?, matched_paths=?, matched_terms=?, reason=?, jev_payroll=? "
            "WHERE repo=? AND pr_id=?",
            (
                title, author, state, 1 if payroll else 0, 1 if draft else 0,
                source_branch, destination_branch, url, source_commit, updated_on,
                file_count, paths, terms, reason, jev_payroll, repo, pr_id,
            ),
        )
        conn.commit()
        return existing["source_commit"] != source_commit

    def touch_pull_request(
        self,
        *,
        repo: str,
        pr_id: int,
        title: str,
        author: str,
        state: str,
        updated_on: str,
        payroll: bool,
        draft: bool,
    ) -> None:
        """Refresh metadata for a commit already judged — no re-inspection."""
        conn = self._connect()
        conn.execute(
            "UPDATE pull_requests SET title=?, author=?, state=?, updated_on=?, "
            "payroll=?, draft=? WHERE repo=? AND pr_id=?",
            (
                title, author, state, updated_on, 1 if payroll else 0,
                1 if draft else 0, repo, pr_id,
            ),
        )
        conn.commit()

    def set_pull_request_state(self, repo: str, pr_id: int, state: str) -> bool:
        """Record that a tracked pull request merged or was declined."""
        conn = self._connect()
        cursor = conn.execute(
            "UPDATE pull_requests SET state=?, draft=0 "
            "WHERE repo=? AND pr_id=? AND state<>?",
            (state, repo, pr_id, state),
        )
        conn.commit()
        return cursor.rowcount > 0

    def delete_pull_request(self, repo: str, pr_id: int) -> bool:
        """Drop a row a caller no longer wants tracked."""
        conn = self._connect()
        cursor = conn.execute(
            "DELETE FROM pull_requests WHERE repo=? AND pr_id=?", (repo, pr_id)
        )
        conn.commit()
        return cursor.rowcount > 0

    # ── Payroll verdicts ──────────────────────────────────────────

    def get_payroll_check(
        self, repo: str, pr_id: int, source_commit: str
    ) -> PayrollCheck | None:
        row = self._connect().execute(
            "SELECT * FROM payroll_checks WHERE repo=? AND pr_id=? AND source_commit=?",
            (repo, pr_id, source_commit),
        ).fetchone()
        if row is None:
            return None
        return PayrollCheck(
            repo=row["repo"],
            pr_id=row["pr_id"],
            source_commit=row["source_commit"],
            payroll=bool(row["payroll"]),
            jev_payroll=row["jev_payroll"],
            checked_at=row["checked_at"],
        )

    def record_payroll_check(
        self,
        *,
        repo: str,
        pr_id: int,
        source_commit: str,
        payroll: bool,
        jev_payroll: float | None,
    ) -> None:
        """Remember this commit's verdict and forget the commits before it."""
        conn = self._connect()
        conn.execute(
            "INSERT INTO payroll_checks (repo, pr_id, source_commit, payroll, "
            "jev_payroll, checked_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(repo, pr_id, source_commit) DO UPDATE SET "
            "payroll=excluded.payroll, jev_payroll=excluded.jev_payroll, "
            "checked_at=excluded.checked_at",
            (repo, pr_id, source_commit, 1 if payroll else 0, jev_payroll, time.time()),
        )
        conn.execute(
            "DELETE FROM payroll_checks WHERE repo=? AND pr_id=? AND source_commit<>?",
            (repo, pr_id, source_commit),
        )
        conn.commit()

    def delete_payroll_check(self, repo: str, pr_id: int) -> bool:
        """Forget a verdict, so the next poll judges the pull request again."""
        conn = self._connect()
        cursor = conn.execute(
            "DELETE FROM payroll_checks WHERE repo=? AND pr_id=?", (repo, pr_id)
        )
        conn.commit()
        return cursor.rowcount > 0

    # ── Reviews ───────────────────────────────────────────────────

    def _row_to_review(self, row: sqlite3.Row) -> Review:
        return Review(
            id=row["id"],
            repo=row["repo"],
            target_kind=row["target_kind"],
            subject_key=row["subject_key"],
            pr_id=row["pr_id"],
            branch=row["branch"] or "",
            base_branch=row["base_branch"] or "",
            source_commit=row["source_commit"],
            run_no=row["run_no"],
            status=row["status"],
            stage=row["stage"] or "",
            prompt_version=row["prompt_version"],
            model=row["model"] or "",
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            duration_sec=row["duration_sec"],
            risk_model=row["risk_model"] or "",
            risk_effective=row["risk_effective"] or "",
            risk_reason=row["risk_reason"] or "",
            uat_json=row["uat_json"] or "",
            findings_json=row["findings_json"] or "",
            findings_source=row["findings_source"] or "",
            ticket_gaps_json=row["ticket_gaps_json"] or "",
            tests=row["tests"] or "",
            not_verified=row["not_verified"] or "",
            cost_usd=row["cost_usd"],
            tokens_json=row["tokens_json"] or "",
            result_text=row["result_text"] or "",
            error=row["error"] or "",
            created_at=row["created_at"],
        )

    def get_reviews(self, repo: str, pr_id: int) -> list[Review]:
        """Every PR run for one pull request, newest first."""
        rows = self._connect().execute(
            "SELECT * FROM reviews WHERE repo=? AND target_kind='pr' AND pr_id=? "
            "ORDER BY created_at DESC, id DESC",
            (repo, pr_id),
        ).fetchall()
        return [self._row_to_review(row) for row in rows]

    def get_review(self, review_id: int) -> Review | None:
        row = self._connect().execute(
            "SELECT * FROM reviews WHERE id=?", (review_id,)
        ).fetchone()
        return self._row_to_review(row) if row else None

    def get_reviews_for_commit(
        self, repo: str, pr_id: int, source_commit: str
    ) -> list[Review]:
        """Every PR run of one commit, newest first."""
        rows = self._connect().execute(
            "SELECT * FROM reviews WHERE repo=? AND target_kind='pr' "
            "AND pr_id=? AND source_commit=? "
            "ORDER BY created_at DESC, id DESC",
            (repo, pr_id, source_commit),
        ).fetchall()
        return [self._row_to_review(row) for row in rows]

    def get_local_reviews(self, repo: str, branch: str) -> list[Review]:
        """Every local run for one branch, newest first."""
        rows = self._connect().execute(
            "SELECT * FROM reviews WHERE repo=? AND target_kind='local' "
            "AND branch=? ORDER BY created_at DESC, id DESC",
            (repo, branch),
        ).fetchall()
        return [self._row_to_review(row) for row in rows]

    def get_local_reviews_for_commit(
        self, repo: str, branch: str, source_commit: str, base_branch: str
    ) -> list[Review]:
        """Every local run of one branch+commit+base, newest first."""
        rows = self._connect().execute(
            "SELECT * FROM reviews WHERE repo=? AND target_kind='local' "
            "AND branch=? AND source_commit=? AND base_branch=? "
            "ORDER BY created_at DESC, id DESC",
            (repo, branch, source_commit, base_branch),
        ).fetchall()
        return [self._row_to_review(row) for row in rows]

    def create_review(
        self,
        *,
        repo: str,
        pr_id: int | None = None,
        target_kind: str = "pr",
        branch: str = "",
        base_branch: str = "",
        source_commit: str,
        model: str,
        prompt_version: int | None,
    ) -> Review:
        """Queue one run of a commit. run_no counts from one per target commit."""
        if target_kind == "pr":
            if pr_id is None:
                raise ValueError("a PR review requires pr_id")
            if branch or base_branch:
                raise ValueError("a PR review cannot carry branch/base_branch")
            subject_key = f"pr:{pr_id}"
        elif target_kind == "local":
            if pr_id is not None:
                raise ValueError("a local review cannot carry pr_id")
            if not branch:
                raise ValueError("a local review requires branch")
            if not base_branch:
                raise ValueError("a local review requires base_branch")
            subject_key = f"local:{branch}"
        else:
            raise ValueError(f"unknown target_kind {target_kind!r}")

        conn = self._connect()
        row = conn.execute(
            "SELECT COALESCE(MAX(run_no), 0) + 1 AS next_run FROM reviews "
            "WHERE repo=? AND target_kind=? AND subject_key=? AND source_commit=?",
            (repo, target_kind, subject_key, source_commit),
        ).fetchone()
        cursor = conn.execute(
            "INSERT INTO reviews (repo, target_kind, subject_key, pr_id, branch, "
            "base_branch, source_commit, run_no, status, stage, prompt_version, "
            "model, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                repo, target_kind, subject_key, pr_id, branch, base_branch,
                source_commit, int(row["next_run"]), "queued", "",
                prompt_version, model, time.time(),
            ),
        )
        conn.commit()
        review = self.get_review(int(cursor.lastrowid))
        assert review is not None
        return review

    _REVIEW_UPDATABLE = frozenset(
        {
            "status", "stage", "model", "prompt_version", "started_at",
            "finished_at", "duration_sec", "risk_model", "risk_effective",
            "risk_reason", "uat_json", "findings_json", "ticket_gaps_json",
            "findings_source", "tests", "not_verified", "cost_usd",
            "tokens_json", "result_text", "error",
        }
    )

    def update_review(self, review_id: int, **fields) -> None:
        """Write the fields a run has learned so far."""
        unknown = set(fields) - self._REVIEW_UPDATABLE
        if unknown:
            raise ValueError(f"unknown review columns: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{name}=?" for name in fields)
        conn = self._connect()
        conn.execute(
            f"UPDATE reviews SET {assignments} WHERE id=?",
            (*fields.values(), review_id),
        )
        conn.commit()

    def abandon_incomplete_reviews(self, error: str) -> int:
        """Close runs a previous process left queued or running.

        Without this a restart leaves a 'running' row that makes every later
        review of that commit answer 409.
        """
        conn = self._connect()
        now = time.time()
        cursor = conn.execute(
            "UPDATE reviews SET status='failed', error=?, finished_at=?, "
            "duration_sec=? - COALESCE(started_at, created_at) "
            "WHERE status IN ('queued', 'running')",
            (error, now, now),
        )
        conn.commit()
        return cursor.rowcount
