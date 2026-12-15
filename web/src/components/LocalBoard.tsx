import type { JSX } from 'preact'
import type { LocalBranch, RunningReview } from '../types'
import { repoName } from '../lib/payrollGroups'
import { absoluteTime, relativeTime } from '../lib/time'
import { Elapsed } from './Elapsed'
import { ProgressBar } from './ProgressSteps'
import { LocalChip } from './ReviewChip'

interface LocalBoardProps {
  branches: LocalBranch[]
  pending: Record<string, boolean>
  actionErrors: Record<string, string>
  runningReview: RunningReview | false | null
  loading: boolean
  error: string
  totalBranches: number
  onSelfReview: (branch: LocalBranch, force: boolean) => void
  onViewReport: (branch: LocalBranch) => void
  onRetry: () => void
}

export function localKey(repo: string, branch: string): string {
  return `local:${repo}:${branch}`
}

/** Branches kept out of the local board rows, counts, and totals. */
export const HIDDEN_LOCAL_BRANCHES: readonly string[] = ['uat', 'release', 'master']

export function isHiddenLocalBranch(branch: string): boolean {
  return HIDDEN_LOCAL_BRANCHES.includes(branch.trim().toLowerCase())
}

export function LocalBoard({
  branches,
  pending,
  actionErrors,
  runningReview,
  loading,
  error,
  totalBranches,
  onSelfReview,
  onViewReport,
  onRetry,
}: LocalBoardProps): JSX.Element {
  const groups: Array<{ repo: string; branches: LocalBranch[] }> = []
  const byRepo = new Map<string, { repo: string; branches: LocalBranch[] }>()
  for (const branch of branches) {
    let group = byRepo.get(branch.repo)
    if (!group) {
      group = { repo: branch.repo, branches: [] }
      byRepo.set(branch.repo, group)
      groups.push(group)
    }
    group.branches.push(branch)
  }

  return (
    <section class="board" aria-label="Local branches">
      <div class="ledger">
        {error && (
          <div class="state" role="alert">
            <p class="state-text">{error}</p>
            <button type="button" class="button" onClick={onRetry}>
              Retry
            </button>
          </div>
        )}

        {!error && loading && branches.length === 0 && <LocalSkeleton />}

        {!error && !loading && branches.length === 0 && (
          <div class="state">
            <p class="state-title">{totalBranches === 0 ? 'No local branches' : 'No results'}</p>
            {totalBranches === 0 && (
              <p class="state-text">No local branches were found for the configured repositories.</p>
            )}
          </div>
        )}

        {!error && groups.length > 0 && (
          <div class="local-group-list" aria-busy={loading}>
            {groups.map((group) => (
              <section class="local-group" key={group.repo} aria-label={repoName(group.repo)}>
                <header class="local-group-head">
                  <span class="local-group-repo mono">{repoName(group.repo)}</span>
                  <span class="group-chip">
                    {group.branches.length} {group.branches.length === 1 ? 'branch' : 'branches'}
                  </span>
                </header>
                <div class="local-rows">
                  {group.branches.map((branch) => {
                    const key = localKey(branch.repo, branch.branch)
                    return (
                      <LocalRow
                        key={key}
                        branch={branch}
                        pending={Boolean(pending[key])}
                        error={actionErrors[key] ?? ''}
                        runningReview={runningReview}
                        onSelfReview={onSelfReview}
                        onViewReport={onViewReport}
                      />
                    )
                  })}
                </div>
              </section>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

function LocalRow({
  branch,
  pending,
  error,
  runningReview,
  onSelfReview,
  onViewReport,
}: {
  branch: LocalBranch
  pending: boolean
  error: string
  runningReview: RunningReview | false | null
  onSelfReview: (branch: LocalBranch, force: boolean) => void
  onViewReport: (branch: LocalBranch) => void
}): JSX.Element {
  const running = branch.review_status === 'running'
  const queued = branch.review_status === 'queued'
  const done = branch.review_status === 'done'
  const failed = branch.review_status === 'failed'
  const parseFailed = branch.review_status === 'parse_failed'
  const none = !running && !queued && !done && !failed && !parseFailed
  const activeRun =
    running &&
    runningReview &&
    runningReview.target_kind === 'local' &&
    runningReview.repo === branch.repo &&
    runningReview.branch === branch.branch
      ? runningReview
      : null
  const startedAt = activeRun ? activeRun.started_at : 0
  const base = branch.default_base || branch.base_branch
  const canReview = Boolean(base)
  const commitSubject = branch.commit_subject?.trim() || '—'

  return (
    <div class="pr-row local-row">
      <div class="pr-main">
        <span class="badge badge--local">Local</span>
        <div class="local-main">
          <span class="local-branch mono" title={branch.branch}>
            {branch.branch}
          </span>
          <span class="local-commit-subject" title={commitSubject}>
            {commitSubject}
          </span>
        </div>
        <span class="local-commit mono" title={branch.head_commit}>
          {branch.head_commit.slice(0, 7)}
        </span>
        {branch.current && <span class="group-chip group-chip--current">Current</span>}
        <span class="pr-time mono" title={absoluteTime(branch.updated_on)}>
          {relativeTime(branch.updated_on)}
        </span>
        <LocalChip branch={branch} />

        {error && <span class="pr-error">{error}</span>}
        {!canReview && (
          <span class="local-note">No base branch available to review this branch.</span>
        )}
      </div>

      <div class="pr-actions">
        {running && (
          <button type="button" class="button button--primary button--small" disabled>
            Running
            {startedAt > 0 && <Elapsed from={startedAt} />}
          </button>
        )}

        {queued && (
          <button type="button" class="button button--primary button--small" disabled>
            Queued
          </button>
        )}

        {none && (
          <button
            type="button"
            class="button button--primary button--small"
            disabled={pending || !canReview}
            onClick={() => onSelfReview(branch, false)}
          >
            Self-review
          </button>
        )}

        {done && !branch.stale && (
          <>
            <button type="button" class="button button--small" onClick={() => onViewReport(branch)}>
              View report
            </button>
            <button
              type="button"
              class="button button--ghost button--small"
              disabled={pending || !canReview}
              onClick={() => onSelfReview(branch, true)}
            >
              Re-run
            </button>
          </>
        )}

        {done && branch.stale && (
          <>
            <button
              type="button"
              class="button button--primary button--small"
              disabled={pending || !canReview}
              onClick={() => onSelfReview(branch, false)}
            >
              Self-review
            </button>
            <button
              type="button"
              class="button button--ghost button--small"
              onClick={() => onViewReport(branch)}
            >
              View report
            </button>
          </>
        )}

        {failed && (
          <button type="button" class="button button--small" onClick={() => onViewReport(branch)}>
            View report
          </button>
        )}

        {parseFailed && (
          <button type="button" class="button button--small" onClick={() => onViewReport(branch)}>
            View report
          </button>
        )}
      </div>

      {(running || queued) && (
        <div class="pr-progress">
          <ProgressBar stage={branch.review_stage} status={branch.review_status} />
        </div>
      )}
    </div>
  )
}

function LocalSkeleton(): JSX.Element {
  return (
    <div class="skel-board" aria-hidden="true">
      {[0, 1, 2, 3].map((index) => (
        <div class="skel-row" key={index}>
          <span class="skel skel--title" />
          <span class="skel skel--meta" />
          <span class="skel skel--side" />
        </div>
      ))}
    </div>
  )
}
