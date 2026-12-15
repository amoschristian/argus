import type { JSX } from 'preact'
import { useCallback, useEffect, useMemo, useState } from 'preact/hooks'
import type {
  LocalBranchDetail,
  PullRequestDetail,
  ReportTarget,
  ReviewDetail,
} from '../types'
import {
  getLocalBranch,
  getPullRequest,
  getReview,
  startLocalReview,
  startReview,
} from '../lib/api'
import { ticketOf, ticketOfBranch, repoName } from '../lib/payrollGroups'
import { absoluteTime, relativeTime } from '../lib/time'
import { formatModel } from '../lib/review'
import { Elapsed } from './Elapsed'
import { ProgressSteps } from './ProgressSteps'
import {
  FindingsPanel,
  RawPanel,
  RiskCard,
  TicketGapsPanel,
  VerificationPanel,
} from './ReviewContent'

interface ReportProps {
  target: ReportTarget
  onBack: () => void
}

type ReportDetail = PullRequestDetail | LocalBranchDetail

export function Report({ target, onBack }: ReportProps): JSX.Element {
  const kind = target.kind
  const repo = target.repo
  const prId = target.kind === 'pr' ? target.prId : null
  const branch = target.kind === 'local' ? target.branch : null

  const [detail, setDetail] = useState<ReportDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [olderRun, setOlderRun] = useState<ReviewDetail | null>(null)
  const [pending, setPending] = useState(false)
  const [actionError, setActionError] = useState('')

  const load = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true)
      try {
        let data: ReportDetail
        if (kind === 'pr' && prId !== null) {
          data = await getPullRequest(repo, prId)
        } else {
          data = await getLocalBranch(repo, branch ?? '')
        }
        setDetail(data)
        setError('')
      } catch (caught) {
        setError((caught as Error).message)
      } finally {
        setLoading(false)
      }
    },
    [kind, repo, prId, branch],
  )

  useEffect(() => {
    void load(false)
  }, [load])

  useEffect(() => {
    const timer = setInterval(() => void load(true), 30000)
    return () => clearInterval(timer)
  }, [load])

  const olderBusy = olderRun?.status === 'queued' || olderRun?.status === 'running'

  useEffect(() => {
    if (!olderBusy || selectedId === null) return
    const id = selectedId
    const timer = setInterval(() => {
      getReview(id).then(setOlderRun).catch(() => undefined)
    }, 30000)
    return () => clearInterval(timer)
  }, [olderBusy, selectedId])

  const latest = detail?.latest_review ?? null

  const run = useMemo(() => {
    if (selectedId === null) return latest
    if (latest && latest.id === selectedId) return latest
    if (olderRun && olderRun.id === selectedId) return olderRun
    return latest
  }, [selectedId, latest, olderRun])

  const prDetail = detail && kind === 'pr' ? (detail as PullRequestDetail) : null
  const localDetail = detail && kind === 'local' ? (detail as LocalBranchDetail) : null
  const localBase = localDetail ? localDetail.default_base || localDetail.base_branch : ''
  const canStart = kind === 'pr' || Boolean(localBase)
  const stale = Boolean(run && detail && run.source_commit !== detail.source_commit)
  const ticket = prDetail ? ticketOf(prDetail) : localDetail ? ticketOfBranch(localDetail.branch) : null

  function selectRun(id: number) {
    setSelectedId(id)
    setActionError('')
    if (latest && latest.id === id) {
      setOlderRun(null)
      return
    }
    getReview(id).then(setOlderRun).catch((caught) => setActionError((caught as Error).message))
  }

  async function startRun(force: boolean) {
    if (kind === 'local' && !localBase) {
      setActionError('No base branch available to start a review.')
      return
    }
    setPending(true)
    setActionError('')
    try {
      const result =
        kind === 'pr' && prId !== null
          ? await startReview(repo, prId, force)
          : await startLocalReview(repo, branch ?? '', localBase, force)
      if (result.status === 200 && result.review) {
        setSelectedId(result.review.id)
        setOlderRun(result.review)
      } else {
        setSelectedId(null)
        setOlderRun(null)
      }
      await load(true)
    } catch (caught) {
      setActionError((caught as Error).message)
    } finally {
      setPending(false)
    }
  }

  return (
    <div class="report">
      <div class="report-bar">
        <button type="button" class="back" onClick={onBack}>
          {kind === 'local' ? '← Local branches' : '← Pull requests'}
        </button>
        {run?.status === 'done' && !stale && (
          <button
            type="button"
            class="button button--primary button--small"
            disabled={pending || !canStart}
            onClick={() => void startRun(true)}
          >
            Re-run
          </button>
        )}
      </div>

      {error && !detail && (
        <div class="state" role="alert">
          <p class="state-text">{error}</p>
          <button type="button" class="button" onClick={() => void load(false)}>
            Retry
          </button>
        </div>
      )}

      {!error && loading && !detail && <ReportSkeleton />}

      {detail && (
        <>
          <header class="report-head">
            <div class="report-head-row">
              {ticket && <span class="report-ticket mono">{ticket}</span>}
              {localDetail && <span class="badge badge--local">Local</span>}
              {prDetail && (
                <a
                  class="button button--small report-open"
                  href={prDetail.url}
                  target="_blank"
                  rel="noreferrer"
                  title="Open pull request"
                >
                  Open pull request
                </a>
              )}
            </div>
            <h1 class="report-title">
              {prDetail ? prDetail.title : localDetail?.branch ?? ''}
            </h1>
            <dl class="report-meta">
              {prDetail ? (
                <>
                  <div class="report-field">
                    <dt>Pull request</dt>
                    <dd>
                      {repoName(prDetail.repo)} #{prDetail.pr_id}
                    </dd>
                  </div>
                  <div class="report-field">
                    <dt>Author</dt>
                    <dd>{prDetail.author || '—'}</dd>
                  </div>
                  <div class="report-field">
                    <dt>Updated</dt>
                    <dd title={absoluteTime(detail.updated_on)}>
                      {relativeTime(detail.updated_on)}
                    </dd>
                  </div>
                  <div class="report-field">
                    <dt>Branch</dt>
                    <dd class="report-field-id">
                      {detail.source_branch} → {detail.destination_branch}
                    </dd>
                  </div>
                  <div class="report-field">
                    <dt>Commit</dt>
                    <dd class="report-field-id">{detail.source_commit.slice(0, 12)}</dd>
                  </div>
                </>
              ) : (
                <>
                  <div class="report-field">
                    <dt>Repository</dt>
                    <dd>{repoName(detail.repo)}</dd>
                  </div>
                  <div class="report-field">
                    <dt>Branch</dt>
                    <dd class="report-field-id">
                      {detail.source_branch} → {localBase || '—'}
                    </dd>
                  </div>
                  <div class="report-field">
                    <dt>Commit</dt>
                    <dd class="report-field-id">{detail.source_commit.slice(0, 12)}</dd>
                  </div>
                  <div class="report-field">
                    <dt>Updated</dt>
                    <dd title={absoluteTime(detail.updated_on)}>
                      {relativeTime(detail.updated_on)}
                    </dd>
                  </div>
                </>
              )}
              {run?.status === 'done' && (
                <div class="report-field">
                  <dt>Reviewed</dt>
                  <dd>{runMeta(run)}</dd>
                </div>
              )}
            </dl>
          </header>

          {detail.reviews.length > 1 && (
            <div class="run-chips" role="group" aria-label="Review runs">
              {detail.reviews.map((review) => {
                const label = formatModel(review.model)
                return (
                  <button
                    type="button"
                    key={review.id}
                    class={`run-chip mono${review.id === run?.id ? ' is-active' : ''}`}
                    aria-pressed={review.id === run?.id}
                    onClick={() => selectRun(review.id)}
                    title={review.model}
                  >
                    <span>
                      Run #{review.run_no} · {review.status} ·{' '}
                      {relativeTime(review.finished_at ?? review.started_at)}
                    </span>
                    <span class="run-model">
                      {label.name} · {label.effort}
                    </span>
                  </button>
                )
              })}
            </div>
          )}

          {stale && detail && run && (
            <div class="stale-bar">
              <span class="mono">
                Reviewed {run.source_commit.slice(0, 7)} · new commit{' '}
                {detail.source_commit.slice(0, 7)}
              </span>
              <button
                type="button"
                class="button button--small"
                disabled={pending || !canStart}
                onClick={() => void startRun(true)}
              >
                Re-run
              </button>
            </div>
          )}

          {actionError && <p class="action-error">{actionError}</p>}
          {kind === 'local' && !canStart && !actionError && (
            <p class="action-error">No base branch available to start a review.</p>
          )}

          {run === null && (
            <section class="panel review-empty">
              <div class="panel-head">
                <h2>Not reviewed yet</h2>
              </div>
              <button
                type="button"
                class="button button--primary"
                disabled={pending || !canStart}
                onClick={() => void startRun(false)}
              >
                Self-review
              </button>
            </section>
          )}

          {run && (run.status === 'queued' || run.status === 'running') && (
            <section class="panel review-running">
              <div class="panel-head">
                <ProgressSteps stage={run.stage} status={run.status} />
                <p class="running-line mono">
                  <Elapsed from={run.started_at ?? run.created_at} />
                </p>
              </div>
            </section>
          )}

          {run && (run.status === 'failed' || run.status === 'parse_failed') && (
            <>
              <section class="panel">
                <div class="panel-head">
                  <h2>{run.status === 'parse_failed' ? 'Parse failed' : 'Failed'}</h2>
                </div>
                {run.error && <p class="error-text mono">{run.error}</p>}
                <button
                  type="button"
                  class="button button--primary"
                  disabled={pending || !canStart}
                  onClick={() => void startRun(true)}
                >
                  Re-run
                </button>
              </section>
              {run.status === 'parse_failed' && run.result_text && (
                <RawPanel text={run.result_text} />
              )}
            </>
          )}

          {run?.status === 'done' && (
            <>
              <RiskCard run={run} />
              <FindingsPanel findings={run.findings ?? []} />
              {(run.ticket_gaps?.length ?? 0) > 0 && (
                <TicketGapsPanel gaps={run.ticket_gaps ?? []} />
              )}
              <VerificationPanel run={run} />
              {run.result_text && <RawPanel text={run.result_text} meta={runModel(run)} />}
            </>
          )}
        </>
      )}
    </div>
  )
}

function runMeta(run: ReviewDetail): string {
  return [
    absoluteTime(run.finished_at),
    run.duration_sec !== null ? `${Math.round(run.duration_sec)}s` : '',
    `run #${run.run_no}`,
  ]
    .filter(Boolean)
    .join(' · ')
}

/** Model, prompt version and captured cost belong to the run, not the header. */
function runModel(run: ReviewDetail): string | undefined {
  const parts = [
    run.model,
    run.prompt_version !== null ? `prompt v${run.prompt_version}` : '',
    run.cost_usd !== null ? formatCost(run.cost_usd) : '',
  ]
  return parts.filter(Boolean).join(' · ') || undefined
}

/** Sub-dollar runs need the third decimal: $0.036, not $0.04. */
function formatCost(cost: number): string {
  return `$${cost >= 1 ? cost.toFixed(2) : cost.toFixed(3)}`
}

function ReportSkeleton(): JSX.Element {
  return (
    <div class="report-skeleton" aria-hidden="true">
      <span class="skel skel--kicker" />
      <span class="skel skel--title-lg" />
      <span class="skel skel--meta" />
      <span class="skel skel--panel" />
      <span class="skel skel--panel" />
    </div>
  )
}
