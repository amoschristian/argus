# Argus

Payroll pull-request board for three Bitbucket repositories
(`theomarshal/yuvohub`, `theomarshal/yuvo-web`, `theomarshal/hreasily-yii`).

It polls Bitbucket, keeps every open pull request — draft or not — and decides
which ones touch payroll: changed paths against per-repo `pathPatterns`, then
title/description/branch against `keywords`, then Jev (`typesafe/jev`) for what
the rules miss. It serves them over a small JSON API. The board shows all open
pull requests; the API's default is the payroll, non-draft subset. A pull
request can then be self-reviewed on demand: the `reviewer` agent runs
read-only in a detached worktree and Argus stores its report and the structured
summary the board counts.

## Run

```
./run.sh
```

Serves `http://127.0.0.1:9735`. The first run creates `.venv`, installs
`requirements.txt`, builds the board (`web/`, Preact + Vite) and creates
`argus.db`. `HOST` and `PORT` override the bind.

The board is served from `web/dist` at `/`; an unbuilt checkout falls back to a
link page. For UI work run `cd web && npm run dev` (Vite on 5173, proxying
`/api` to 9735) and `npm run build` to refresh what `run.sh` serves.

The Bitbucket token is read at runtime from `BITBUCKET_TOKEN`, else
`ACCESS_TOKEN=` in `~/.ssh/bitbucket_token.token`. Without one the poller stays
off and logs a single warning; the API still answers with an empty board.

## Restart after backend changes

uvicorn imports the Python once at start, so edits under `argus/` need a
restart: find the process (`ss -ltnp | grep 9735`) and kill it, then `./run.sh`
again. `config.json` is read once at import too.

## API

| Endpoint | What it returns |
|---|---|
| `GET /api/status` | repo list, last poll time, open count, and the in-flight review (`false` or its id, repo, PR and stage) |
| `GET /api/prs` | open pull requests, newest first, with the review summary for the current commit. Default is payroll, non-draft only (what Birdeye polls); `?scope=all` returns every open pull request, drafts and non-payroll included (what the board uses) |
| `GET /api/prs/{workspace}/{repo}/{pr_id}` | one pull request, its review run history, and the full `latest_review` |
| `GET /api/reviews/{review_id}` | one review run in full, for a run other than the latest |
| `POST /api/prs/{workspace}/{repo}/{pr_id}/review` | queue a review (`{"force": true}` re-runs a finished commit). 202 queued, 200 already reviewed, 409 already running |
| `POST /api/refresh` | poll Bitbucket now, returns `{changed: n}` |

Reviews run one at a time. Each run records its stage — `fetch`, `worktree`,
`agent`, `parse` — so a run stuck for a long time is visible in `/api/status`.
The agent works in `/tmp/opencode/argus-reviews/run-<id>/wt`, never in the
configured clone's working tree, and the worktree is removed when the run ends.

## systemd

`argus.service` is a user unit template (port 9735); it is not installed or
enabled. Port 9734 belongs to `sticky-notes.service` on this machine, which is
why Argus uses 9735. Change the port in `argus.service`, `config.json` and
`run.sh` together.
