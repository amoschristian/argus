"""Argus — the payroll pull-request board for the three Bitbucket repositories.

Run:  ./run.sh   (builds web/, then serves the API and the board on 127.0.0.1:9735)
Dev:  .venv/bin/uvicorn argus.main:app --host 127.0.0.1 --port 9735
      (the UI itself runs on Vite at 127.0.0.1:5173 and proxies /api here)

Unit 2 added the self-review runner: POST /api/prs/{repo}/{pr_id}/review
queues one, GET /api/status shows the stage it is in. Unit 3 serves the built
Preact board from web/dist. Review requests take an optional `model` and
`effort` (see reviewer.stored_model); /api/status reports the options on offer.
"""

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from typing import Literal

from pydantic import BaseModel

from . import local, reviewer
from .config import REQUEST_EFFORTS, Repo, load_config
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
        "target_kind": review.target_kind,
        "subject_key": review.subject_key,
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
        "target_kind": review.target_kind,
        "subject_key": review.subject_key,
        "pr_id": review.pr_id,
        "branch": review.branch or None,
        "base_branch": review.base_branch or None,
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
        "target_kind": "pr",
        "subject_key": f"pr:{pr.pr_id}",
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


def _configured_repo(name: str) -> Repo | None:
    return next((repo for repo in config.tracker.repos if repo.name == name), None)


def _local_branch_payload(
    branch_info: dict, reviews: list[Review], default_base: str
) -> dict:
    """One local branch plus the state of its review for the current head."""
    head_commit = branch_info["head_commit"]
    current = next((r for r in reviews if r.source_commit == head_commit), None)
    newest = reviews[0] if reviews else None
    base_branch = (
        newest.base_branch if newest and newest.base_branch else default_base
    )
    latest_review_id = current.id if current else (newest.id if newest else None)
    return {
        "target_kind": "local",
        "subject_key": f"local:{branch_info['branch']}",
        "repo": branch_info["repo"],
        "branch": branch_info["branch"],
        "base_branch": base_branch,
        "default_base": default_base,
        "head_commit": head_commit,
        "current": bool(branch_info["current"]),
        "updated_on": branch_info["updated_on"],
        "commit_subject": branch_info.get("commit_subject") or "",
        "review_status": current.status if current else "none",
        "review_stage": current.stage if current else None,
        "risk_effective": (current.risk_effective or None) if current else None,
        **_findings_counts(current),
        "reviewed_at": current.finished_at if current else None,
        # A finished review of an older commit describes code that is gone.
        "stale": any(
            r.status == "done" and r.source_commit != head_commit for r in reviews
        ),
        "latest_review_id": latest_review_id,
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
        "review_options": {
            "runner": config.review.runner,
            "models": list(config.review.models),
            "efforts": list(REQUEST_EFFORTS),
            "default_model": config.review.model.partition("#")[0],
            "auto_high_files": config.review.auto_high_files,
            "auto_high_lines": config.review.auto_high_lines,
        },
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


@app.get("/api/local/branches")
async def api_local_branches():
    """All local branches of configured repos, with their latest review state."""
    entries = await local.list_branches(config.tracker.repos)
    order = {repo.name: index for index, repo in enumerate(config.tracker.repos)}
    entries.sort(
        key=lambda item: (order.get(item["repo"], len(order)), item["branch"])
    )
    payloads = []
    for entry in entries:
        repository = _configured_repo(entry["repo"])
        default_base = repository.default_base if repository else entry["default_base"]
        reviews = database.get_local_reviews(entry["repo"], entry["branch"])
        payloads.append(_local_branch_payload(entry, reviews, default_base))
    return payloads


@app.get("/api/local/branch")
async def api_local_branch(repo: str, branch: str):
    """One local branch, mirroring the PR detail payload for the report."""
    repository = _configured_repo(repo)
    if repository is None:
        raise HTTPException(status_code=404, detail="repository not configured")
    try:
        branch = local.validate_ref(branch, "branch")
    except local.InvalidRef as error:
        raise HTTPException(status_code=400, detail=str(error))
    branch_info = await local.get_branch(repository, branch)
    if branch_info is None:
        raise HTTPException(status_code=404, detail="branch not found")
    reviews = database.get_local_reviews(repo, branch)
    payload = _local_branch_payload(branch_info, reviews, repository.default_base)
    payload.pop("latest_review_id", None)
    current = next(
        (r for r in reviews if r.source_commit == branch_info["head_commit"]), None
    )
    latest = current or (reviews[0] if reviews else None)
    payload.update(
        {
            "source_commit": branch_info["head_commit"],
            "source_branch": branch,
            "destination_branch": payload["base_branch"],
            "reviews": [_review_summary(review) for review in reviews],
            "latest_review": _review_detail(latest) if latest else None,
        }
    )
    return payload


class LocalReviewRequest(BaseModel):
    repo: str
    branch: str
    base: str | None = None
    force: bool = False
    model: str | None = None
    effort: Literal["auto", "low", "medium", "high"] | None = None


@app.post("/api/local/reviews")
async def api_start_local_review(body: LocalReviewRequest):
    """Queue a review of a local branch at its current head commit."""
    repository = _configured_repo(body.repo)
    if repository is None:
        raise HTTPException(status_code=404, detail="repository not configured")
    if not str(repository.local_path) or not repository.local_path.is_dir():
        raise HTTPException(status_code=400, detail="repository local path not found")

    _check_review_options(body.model, body.effort)
    base = (body.base or "").strip() or repository.default_base
    if not base:
        raise HTTPException(
            status_code=400,
            detail="base branch is required (no base given and no defaultBase configured)",
        )
    try:
        local.validate_ref(base, "base branch")
    except local.InvalidRef as error:
        raise HTTPException(status_code=400, detail=str(error))
    try:
        branch = local.validate_ref(body.branch, "branch")
    except local.InvalidRef as error:
        raise HTTPException(status_code=400, detail=str(error))
    try:
        head_commit = await local.resolve_branch(repository.local_path, branch)
    except local.BranchNotFound:
        raise HTTPException(status_code=404, detail="branch not found")
    except local.InvalidRef as error:
        raise HTTPException(status_code=400, detail=str(error))
    except local.LocalGitError as error:
        raise HTTPException(status_code=400, detail=str(error))

    try:
        review, created = reviewer.enqueue_local(
            repository.name, branch, base, head_commit, bool(body.force),
            body.model, body.effort,
        )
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


@app.get("/api/reviews/{review_id}")
async def api_review(review_id: int):
    """One run by id, so the report can show a run other than the latest."""
    review = database.get_review(review_id)
    if review is None:
        raise HTTPException(status_code=404, detail="review not found")
    return _review_detail(review)


class ReviewRequest(BaseModel):
    force: bool = False
    model: str | None = None
    effort: Literal["auto", "low", "medium", "high"] | None = None


def _check_review_options(model: str | None, effort: str | None) -> None:
    """400 for a model or effort the runner does not offer, before queueing."""
    try:
        reviewer.stored_model(config.review, model, effort)
    except reviewer.InvalidReviewOptions as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.post("/api/prs/{repo:path}/{pr_id}/review")
async def api_start_review(repo: str, pr_id: int, body: ReviewRequest | None = None):
    pr = database.get_pull_request(repo, pr_id)
    if pr is None:
        raise HTTPException(status_code=404, detail="pull request not tracked")
    force = bool(body.force) if body else False
    model = body.model if body else None
    effort = body.effort if body else None
    _check_review_options(model, effort)
    try:
        review, created = reviewer.enqueue(
            repo, pr_id, pr.source_commit, force, model, effort
        )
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
