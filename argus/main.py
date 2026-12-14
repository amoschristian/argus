"""Argus — the payroll pull-request board for the three Bitbucket repositories.

Run:  ./run.sh   (builds web/, then serves the API and the board on 127.0.0.1:9735)
Dev:  .venv/bin/uvicorn argus.main:app --host 127.0.0.1 --port 9735
      (the UI itself runs on Vite at 127.0.0.1:5173 and proxies /api here)

Unit 2 added the self-review runner: POST /api/prs/{repo}/{pr_id}/review
queues one, GET /api/status shows the stage it is in. Unit 3 serves the built
Preact board from web/dist.
"""

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import reviewer
from .config import load_config
from .db import Database, PullRequest, Review
from .tracker import Tracker

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
# httpx logs every Bitbucket call at INFO; the tracker logs what matters.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

config = load_config()
database = Database(config.database)
tracker = Tracker(config.tracker, database)

PAGE = """<!doctype html>
<title>Argus</title>
<body style="font-family: system-ui; background:#0f1117; color:#e8e6e3; padding:40px">
<h1>Argus</h1>
<p>Payroll pull-request tracker. The board UI arrives in a later unit.</p>
<ul>
  <li><a href="/api/status">/api/status</a></li>
  <li><a href="/api/prs">/api/prs</a></li>
</ul>
</body>"""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await reviewer.start(database, config)
    await tracker.start()
    yield
    await tracker.stop()
    await reviewer.stop()


app = FastAPI(title="Argus", lifespan=lifespan)


# ── review summary ────────────────────────────────────────────────

CRITICAL_SEVERITIES = ("security", "critical")
MAJOR_SEVERITIES = ("major",)


def _findings_counts(review: Review | None) -> dict:
    """How many findings, and how many block the release."""
    if review is None or not review.findings_json:
        return {"findings_count": 0, "critical_count": 0, "major_count": 0}
    try:
        findings = json.loads(review.findings_json)
    except json.JSONDecodeError:
        logger.warning("review findings_json is not valid JSON review=%s", review.id)
        findings = []
    if not isinstance(findings, list):
        findings = []

    critical = major = 0
    for finding in findings:
        severity = ""
        if isinstance(finding, dict):
            severity = str(finding.get("severity") or "").strip().lower()
        if severity in CRITICAL_SEVERITIES:
            critical += 1
        elif severity in MAJOR_SEVERITIES:
            major += 1
    return {"findings_count": len(findings), "critical_count": critical, "major_count": major}


def _review_summary(review: Review) -> dict:
    """One review run, as the board and the run history need it."""
    return {
        "id": review.id,
        "source_commit": review.source_commit,
        "run_no": review.run_no,
        "status": review.status,
        "stage": review.stage,
        "risk_effective": review.risk_effective or None,
        **_findings_counts(review),
        "started_at": review.started_at,
        "finished_at": review.finished_at,
        "model": review.model,
        "cost_usd": review.cost_usd,
        "tokens": _stored_json(review.tokens_json, review.id),
    }


def _stored_json(raw: str, review_id: int):
    """A JSON column as a value; empty means the run never stored one."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("review column is not valid JSON review=%s", review_id)
        return None


def _review_detail(review: Review) -> dict:
    """One full review run, including the text the agent produced."""
    return {
        "id": review.id,
        "repo": review.repo,
        "pr_id": review.pr_id,
        "source_commit": review.source_commit,
        "run_no": review.run_no,
        "status": review.status,
        "stage": review.stage,
        "prompt_version": review.prompt_version,
        "model": review.model,
        "started_at": review.started_at,
        "finished_at": review.finished_at,
        "duration_sec": review.duration_sec,
        "risk_model": review.risk_model or None,
        "risk_effective": review.risk_effective or None,
        "risk_reason": review.risk_reason or None,
        "uat": _stored_json(review.uat_json, review.id),
        "findings": _stored_json(review.findings_json, review.id),
        "findings_source": review.findings_source or None,
        "ticket_gaps": _stored_json(review.ticket_gaps_json, review.id),
        "tests": review.tests or None,
        "not_verified": review.not_verified or None,
        "cost_usd": review.cost_usd,
        "tokens": _stored_json(review.tokens_json, review.id),
        "result_text": review.result_text or None,
        "error": review.error or None,
        "created_at": review.created_at,
    }


def _pull_request_payload(pr: PullRequest, reviews: list[Review]) -> dict:
    """A pull request plus the state of its review for the current commit."""
    current = next((r for r in reviews if r.source_commit == pr.source_commit), None)
    return {
        "id": pr.id,
        "repo": pr.repo,
        "pr_id": pr.pr_id,
        "title": pr.title,
        "author": pr.author,
        "state": pr.state,
        "payroll": pr.payroll,
        "draft": pr.draft,
        "source_branch": pr.source_branch,
        "destination_branch": pr.destination_branch,
        "source_commit": pr.source_commit,
        "url": pr.url,
        "updated_on": pr.updated_on,
        "file_count": pr.file_count,
        "matched_paths": pr.matched_paths,
        "matched_terms": pr.matched_terms,
        "reason": pr.reason,
        "jev_payroll": pr.jev_payroll,
        "created_at": pr.created_at,
        "review_status": current.status if current else "none",
        "review_stage": current.stage if current else None,
        "risk_effective": (current.risk_effective or None) if current else None,
        **_findings_counts(current),
        "reviewed_at": current.finished_at if current else None,
        # A finished review of an older commit describes code that is gone.
        "stale": any(
            r.status == "done" and r.source_commit != pr.source_commit for r in reviews
        ),
    }


# ── api ───────────────────────────────────────────────────────────


@app.get("/api/status")
async def api_status():
    return {
        "ok": True,
        "repos": [repo.name for repo in config.tracker.repos],
        "last_poll_at": tracker.last_poll_at,
        "last_poll_changed": tracker.last_poll_changed,
        "open_count": database.count_open(),
        "running_review": reviewer.running_review or False,
    }


@app.get("/api/prs")
async def api_prs(scope: str = "payroll"):
    """Open pull requests: the payroll set by default, or `scope=all` for the board.

    Birdeye polls this with no parameters, so the default must keep meaning
    payroll, non-draft only.
    """
    if scope == "all":
        pull_requests = database.get_pull_requests(
            payroll_only=False, include_drafts=True
        )
    elif scope == "payroll":
        pull_requests = database.get_pull_requests()
    else:
        raise HTTPException(
            status_code=400, detail="scope must be 'payroll' or 'all'"
        )
    return [
        _pull_request_payload(pr, database.get_reviews(pr.repo, pr.pr_id))
        for pr in pull_requests
    ]


@app.get("/api/prs/{repo:path}/{pr_id}")
async def api_pr(repo: str, pr_id: int):
    # `repo` is "workspace/repository", so the path converter has to allow the
    # slash: /api/prs/theomarshal/yuvohub/12000.
    pr = database.get_pull_request(repo, pr_id)
    if pr is None:
        raise HTTPException(status_code=404, detail="pull request not tracked")
    reviews = database.get_reviews(repo, pr_id)
    current = next((r for r in reviews if r.source_commit == pr.source_commit), None)
    latest = current or (reviews[0] if reviews else None)
    return {
        **_pull_request_payload(pr, reviews),
        "reviews": [_review_summary(review) for review in reviews],
        "latest_review": _review_detail(latest) if latest else None,
    }


@app.get("/api/reviews/{review_id}")
async def api_review(review_id: int):
    """One run by id, so the report can show a run other than the latest."""
    review = database.get_review(review_id)
    if review is None:
        raise HTTPException(status_code=404, detail="review not found")
    return _review_detail(review)


class ReviewRequest(BaseModel):
    force: bool = False


@app.post("/api/prs/{repo:path}/{pr_id}/review")
async def api_start_review(repo: str, pr_id: int, body: ReviewRequest | None = None):
    pr = database.get_pull_request(repo, pr_id)
    if pr is None:
        raise HTTPException(status_code=404, detail="pull request not tracked")
    force = bool(body.force) if body else False
    try:
        review, created = reviewer.enqueue(repo, pr_id, pr.source_commit, force)
    except reviewer.ReviewConflict:
        return JSONResponse(
            status_code=409, content={"error": "review already running"}
        )
    if created:
        return JSONResponse(
            status_code=202,
            content={"review_id": review.id, "status": review.status},
        )
    return JSONResponse(
        status_code=200,
        content={
            "review_id": review.id,
            "status": review.status,
            "review": _review_detail(review),
        },
    )


@app.post("/api/refresh")
async def api_refresh():
    """Poll Bitbucket now instead of waiting for the timer."""
    changed = await tracker.poll_once()
    return {"changed": changed}


# ── frontend ──────────────────────────────────────────────────────

# `run.sh` builds the Preact board into web/dist before uvicorn starts. The
# fallback page is for a source checkout that has not been built yet.
DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
INDEX = DIST / "index.html"

if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.api_route(
    "/api/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
def api_not_found(path: str):
    # Unknown /api/* must be a JSON 404, so the UI sees an error rather than an
    # HTML page once the static mount exists.
    raise HTTPException(status_code=404, detail="not found")


@app.get("/", response_class=HTMLResponse)
def index():
    if INDEX.is_file():
        return FileResponse(INDEX, media_type="text/html")
    return PAGE


@app.get("/{path:path}", response_class=HTMLResponse)
def spa(path: str):
    """Serve a built file if there is one, else index.html for the SPA."""
    if not INDEX.is_file():
        raise HTTPException(status_code=404, detail="not found")
    candidate = (DIST / path).resolve()
    if candidate.is_file() and DIST.resolve() in candidate.parents:
        return FileResponse(candidate)
    return FileResponse(INDEX, media_type="text/html")
