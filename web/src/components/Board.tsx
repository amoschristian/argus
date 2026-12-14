import type { JSX } from 'preact'
import { ChevronRight, ExternalLink } from 'lucide-preact'
import type { PullRequest, RunningReview } from '../types'
import { repoName, type TicketGroup } from '../lib/payrollGroups'
import { absoluteTime, relativeTime } from '../lib/time'
import { Elapsed } from './Elapsed'
import { ProgressBar } from './ProgressSteps'
import { GroupChip, PrChip } from './ReviewChip'

interface BoardProps {
  groups: TicketGroup[]
  expanded: string[]
  pending: Record<string, boolean>
  actionErrors: Record<string, string>
  runningReview: RunningReview | false | null
  loading: boolean
  error: string
  totalPrs: number
  onToggle: (key: string) => void
  onSelfReview: (pr: PullRequest, force: boolean) => void
  onViewReport: (pr: PullRequest) => void
  onRetry: () => void
}

function prKey(pr: PullRequest): string {
  return `${pr.repo}:${pr.pr_id}`
}

export function Board({
  groups,
  expanded,
  pending,
  actionErrors,
  runningReview,
  loading,
  error,
  totalPrs,
  onToggle,
  onSelfReview,
  onViewReport,
  onRetry,
}: BoardProps): JSX.Element {
  return (
    <section class="board" aria-label="Pull requests">
      <div class="ledger">
        {error && (
          <div class="state" role="alert">
            <p class="state-text">{error}</p>
            <button type="button" class="button" onClick={onRetry}>
              Retry
            </button>
          </div>
        )}

        {!error && loading && groups.length === 0 && <SkeletonBoard />}

        {!error && !loading && groups.length === 0 && (
          <div class="state">
            <p class="state-title">{totalPrs === 0 ? 'No payroll pull requests' : 'No results'}</p>
          </div>
        )}

        {!error && groups.length > 0 && (
          <div class="group-list" aria-busy={loading}>
            {groups.map((group) => (
              <GroupRow
                key={group.key}
                group={group}
                open={expanded.includes(group.key)}
                pending={pending}
                actionErrors={actionErrors}
                runningReview={runningReview}
                onToggle={onToggle}
                onSelfReview={onSelfReview}
                onViewReport={onViewReport}
              />
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

function GroupRow({
  group,
  open,
  pending,
  actionErrors,
  runningReview,
  onToggle,
  onSelfReview,
  onViewReport,
}: {
  group: TicketGroup
  open: boolean
  pending: Record<string, boolean>
  actionErrors: Record<string, string>
  runningReview: RunningReview | false | null
  onToggle: (key: string) => void
  onSelfReview: (pr: PullRequest, force: boolean) => void
  onViewReport: (pr: PullRequest) => void
}): JSX.Element {
  const files = group.prs.reduce((total, pr) => total + pr.file_count, 0)
  const ticketPrefix = group.ticket ? `${group.ticket}:` : ''
  const displayTitle = ticketPrefix && group.title.startsWith(ticketPrefix)
    ? group.title.slice(ticketPrefix.length).trim()
    : group.title
  return (
    <article class={`group${open ? ' is-open' : ''}`}>
      <button
        type="button"
        class="group-row"
        aria-expanded={open}
        onClick={() => onToggle(group.key)}
      >
        <ChevronRight class="group-caret" aria-hidden="true" />
        <span class="group-main">
          <span class="group-line">
            <span class="group-ticket mono">{group.ticket ?? group.key}</span>
            <span class="group-title" title={group.title}>
              {displayTitle}
            </span>
          </span>
          <span class="group-sub">
            {group.prs.map((pr) => (
              <span class="group-chip mono" key={prKey(pr)}>
                {repoName(pr.repo)} #{pr.pr_id}
              </span>
            ))}
            <span class="group-chip">{files} files</span>
          </span>
        </span>
        <span class="group-side">
          <GroupChip prs={group.prs} />
          <span class="group-time mono" title={absoluteTime(group.updated_on)}>
            {relativeTime(group.updated_on)}
          </span>
        </span>
      </button>

      {open && (
        <div class="group-body">
          {group.prs.map((pr) => (
            <PrRow
              key={prKey(pr)}
              pr={pr}
              pending={Boolean(pending[prKey(pr)])}
              error={actionErrors[prKey(pr)] ?? ''}
              runningReview={runningReview}
              onSelfReview={onSelfReview}
              onViewReport={onViewReport}
            />
          ))}
        </div>
      )}
    </article>
  )
}

function PrRow({
  pr,
  pending,
  error,
  runningReview,
  onSelfReview,
  onViewReport,
}: {
  pr: PullRequest
  pending: boolean
  error: string
  runningReview: RunningReview | false | null
  onSelfReview: (pr: PullRequest, force: boolean) => void
  onViewReport: (pr: PullRequest) => void
}): JSX.Element {
  const running = pr.review_status === 'running'
  const queued = pr.review_status === 'queued'
  const done = pr.review_status === 'done'
  const failed = pr.review_status === 'failed'
  const parseFailed = pr.review_status === 'parse_failed'
  const none = !running && !queued && !done && !failed && !parseFailed
  const startedAt =
    running && runningReview && runningReview.repo === pr.repo && runningReview.pr_id === pr.pr_id
      ? runningReview.started_at
      : 0

  return (
    <div class="pr-row">
      <div class="pr-main">
        <span class="pr-repo mono">{repoName(pr.repo)}</span>
        <span class="pr-id mono">#{pr.pr_id}</span>
        <span class="pr-branches mono" title={`${pr.source_branch} → ${pr.destination_branch}`}>
          {pr.source_branch} → {pr.destination_branch}
        </span>
        <span class="pr-files">{pr.file_count} files</span>
        <span class="pr-time mono" title={absoluteTime(pr.updated_on)}>
          {relativeTime(pr.updated_on)}
        </span>
        <PrChip pr={pr} />
        {error && <span class="pr-error">{error}</span>}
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
            disabled={pending}
            onClick={() => onSelfReview(pr, false)}
          >
            Self-review
          </button>
        )}

        {done && !pr.stale && (
          <>
            <button type="button" class="button button--small" onClick={() => onViewReport(pr)}>
              View report
            </button>
            <button
              type="button"
              class="button button--ghost button--small"
              disabled={pending}
              onClick={() => onSelfReview(pr, true)}
            >
              Re-run
            </button>
          </>
        )}

        {done && pr.stale && (
          <>
            <button
              type="button"
              class="button button--primary button--small"
              disabled={pending}
              onClick={() => onSelfReview(pr, false)}
            >
              Self-review
            </button>
            <button
              type="button"
              class="button button--ghost button--small"
              onClick={() => onViewReport(pr)}
            >
              View report
            </button>
          </>
        )}

        {failed && (
          <button
            type="button"
            class="button button--primary button--small"
            disabled={pending}
            onClick={() => onSelfReview(pr, true)}
          >
            Re-run
          </button>
        )}

        {parseFailed && (
          <>
            <button type="button" class="button button--small" onClick={() => onViewReport(pr)}>
              View report
            </button>
            <button
              type="button"
              class="button button--ghost button--small"
              disabled={pending}
              onClick={() => onSelfReview(pr, true)}
            >
              Re-run
            </button>
          </>
        )}

        <a
          class="icon-button"
          href={pr.url}
          target="_blank"
          rel="noreferrer"
          title="Open pull request"
          aria-label="Open pull request"
        >
          <ExternalLink aria-hidden="true" />
        </a>
      </div>

      {(running || queued) && (
        <div class="pr-progress">
          <ProgressBar stage={pr.review_stage} status={pr.review_status} />
        </div>
      )}
    </div>
  )
}

function SkeletonBoard(): JSX.Element {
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
