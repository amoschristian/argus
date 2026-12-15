import type { JSX } from 'preact'
import type { LocalBranch, RunningReview } from '../types'
import { repoName } from '../lib/payrollGroups'
import { branchState } from '../lib/payrollGroups'
import { absoluteTime, relativeTime, useNow } from '../lib/time'
import { EmptyState } from './EmptyState'
import { ProgressBar } from './ProgressSteps'
import { ReviewActions } from './ReviewActions'
import { StatusBadge, StaleChip } from './StatusBadge'

interface LocalBoardProps {
  branches: LocalBranch[]
  pending: Record<string, boolean>
  actionErrors: Record<string, string>
  runningReview: RunningReview | false | null
  loading: boolean
  error: string
  totalBranches: number
  filterLabels: string[]
  onClearFilters: () => void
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
  filterLabels,
  onClearFilters,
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
          <EmptyState
            empty={totalBranches === 0}
            emptyTitle="No local branches"
            emptyText="No local branches were found for the configured repositories."
            filterLabels={filterLabels}
            onClear={onClearFilters}
          />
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
  const now = useNow()
  const active = branch.review_status === 'running' || branch.review_status === 'queued'
  const activeRun =
    branch.review_status === 'running' &&
    runningReview &&
    runningReview.target_kind === 'local' &&
    runningReview.repo === branch.repo &&
    runningReview.branch === branch.branch
      ? runningReview
      : null
  const base = branch.default_base || branch.base_branch
  const canReview = Boolean(base)
  const commitSubject = branch.commit_subject?.trim() || '—'

  return (
    <div class="pr-row local-row stripe" data-state={branchState(branch)}>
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
          {relativeTime(branch.updated_on, now)}
        </span>
        <StatusBadge
          status={branch.review_status}
          stage={branch.review_stage}
          risk={branch.risk_effective}
          findings={branch.findings_count}
        />
        {branch.stale && branch.review_status === 'done' && <StaleChip />}

        {error && <span class="pr-error">{error}</span>}
        {!canReview && (
          <span class="local-note">No base branch available to review this branch.</span>
        )}
      </div>

      <div class="pr-actions">
        <ReviewActions
          status={branch.review_status}
          stale={branch.stale}
          pending={pending}
          canStart={canReview}
          startedAt={activeRun ? activeRun.started_at : 0}
          onStart={(force) => onSelfReview(branch, force)}
          onView={() => onViewReport(branch)}
        />
      </div>

      {active && (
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
