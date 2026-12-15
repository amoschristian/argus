import type { JSX } from 'preact'
import { ChevronRight, ExternalLink } from 'lucide-preact'
import type { PullRequest, RunningReview } from '../types'
import { groupState, repoName, type TicketGroup } from '../lib/payrollGroups'
import { buildHash, reportRoute } from '../lib/route'
import { absoluteTime, relativeTime, useNow } from '../lib/time'
import { AvatarStack } from './Avatar'
import { EmptyState } from './EmptyState'
import { ProgressBar } from './ProgressSteps'
import { ReviewActions } from './ReviewActions'
import { GroupStatus, StatusBadge, StaleChip } from './StatusBadge'

interface BoardProps {
  groups: TicketGroup[]
  expanded: string[]
  pending: Record<string, boolean>
  actionErrors: Record<string, string>
  runningReview: RunningReview | false | null
  loading: boolean
  error: string
  totalPrs: number
  filterLabels: string[]
  onClearFilters: () => void
  onToggle: (key: string) => void
  onSelfReview: (pr: PullRequest, force: boolean) => void
  onViewReport: (pr: PullRequest) => void
  onRetry: () => void
}

function prKey(pr: PullRequest): string {
  return `${pr.repo}:${pr.pr_id}`
}

/** The people on a group's pull requests, once each, in group order. */
function uniqueAuthors(prs: PullRequest[]): string[] {
  return Array.from(new Set(prs.map((pr) => pr.author).filter(Boolean)))
}

function startedAtOf(pr: PullRequest, runningReview: RunningReview | false | null): number {
  return pr.review_status === 'running' &&
    runningReview &&
    runningReview.repo === pr.repo &&
    runningReview.pr_id === pr.pr_id
    ? runningReview.started_at
    : 0
}

function reportHref(pr: PullRequest): string {
  return buildHash(reportRoute({ kind: 'pr', repo: pr.repo, prId: pr.pr_id }))
}

/** Plain left-click opens in-app; modified clicks keep the browser's link behaviour. */
function plainClick(event: MouseEvent): boolean {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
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
  filterLabels,
  onClearFilters,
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
          <EmptyState
            empty={totalPrs === 0}
            emptyTitle="No pull requests"
            emptyText="No open pull requests were found for the configured repositories."
            filterLabels={filterLabels}
            onClear={onClearFilters}
          />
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
  const now = useNow()
  const single = group.prs.length === 1
  const only = group.prs[0]
  const files = group.prs.reduce((total, pr) => total + pr.file_count, 0)
  const authors = uniqueAuthors(group.prs)
  const ticketPrefix = group.ticket ? `${group.ticket}:` : ''
  const displayTitle = ticketPrefix && group.title.startsWith(ticketPrefix)
    ? group.title.slice(ticketPrefix.length).trim()
    : group.title
  const active = group.prs.some((pr) => pr.review_status === 'running' || pr.review_status === 'queued')
  const error = single ? (actionErrors[prKey(only)] ?? '') : ''

  const body = (
    <span class="group-main">
      <span class="group-line">
        <span class="group-ticket mono">{group.ticket ?? group.key}</span>
        <span class="group-title" title={group.title}>
          {displayTitle}
        </span>
      </span>
      <span class="group-sub">
        <AvatarStack names={authors} />
        {authors.length > 0 && <span class="group-author">{authors.join(', ')}</span>}
        {single ? (
          <>
            <span class="group-chip mono">
              {repoName(only.repo)} #{only.pr_id}
            </span>
            <span class="group-branches mono" title={`${only.source_branch} → ${only.destination_branch}`}>
              {only.source_branch} → {only.destination_branch}
            </span>
          </>
        ) : (
          group.prs.map((pr) => (
            <span class="group-chip mono" key={prKey(pr)}>
              {repoName(pr.repo)} #{pr.pr_id}
            </span>
          ))
        )}
        {group.prs.some((pr) => pr.draft) && <span class="group-chip">Draft</span>}
        <span class="group-chip">{files} files</span>
      </span>
    </span>
  )

  return (
    <article class={`group stripe${open ? ' is-open' : ''}`} data-state={groupState(group.prs)}>
      <div class="group-row">
        {single ? (
          <a
            class="group-lead"
            href={reportHref(only)}
            onClick={(event) => {
              if (!plainClick(event)) return
              event.preventDefault()
              onViewReport(only)
            }}
          >
            <span aria-hidden="true" />
            {body}
          </a>
        ) : (
          <button
            type="button"
            class="group-lead"
            aria-expanded={open}
            onClick={() => onToggle(group.key)}
          >
            <ChevronRight class="group-caret" aria-hidden="true" />
            {body}
          </button>
        )}

        <div class="group-side">
          <GroupStatus prs={group.prs} />
          <span class="group-time mono" title={absoluteTime(group.updated_on)}>
            {relativeTime(group.updated_on, now)}
          </span>
        </div>

        {single && (
          <div class="group-actions">
            <ReviewActions
              status={only.review_status}
              stale={only.stale}
              pending={Boolean(pending[prKey(only)])}
              startedAt={startedAtOf(only, runningReview)}
              onStart={(force) => onSelfReview(only, force)}
              onView={() => onViewReport(only)}
            />
            <a
              class="icon-button"
              href={only.url}
              target="_blank"
              rel="noreferrer"
              title="Open pull request"
              aria-label="Open pull request"
            >
              <ExternalLink aria-hidden="true" />
            </a>
          </div>
        )}
      </div>

      {error && <p class="group-error">{error}</p>}

      {single && active && (
        <div class="group-progress">
          <ProgressBar stage={only.review_stage} status={only.review_status} />
        </div>
      )}

      {!single && open && (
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
  const now = useNow()
  const active = pr.review_status === 'running' || pr.review_status === 'queued'

  return (
    <div class="pr-row">
      <div class="pr-main">
        <span class="pr-repo mono">{repoName(pr.repo)}</span>
        <span class="pr-id mono">#{pr.pr_id}</span>
        {pr.author && <span class="pr-author">by {pr.author}</span>}
        <span class="pr-branches mono" title={`${pr.source_branch} → ${pr.destination_branch}`}>
          {pr.source_branch} → {pr.destination_branch}
        </span>
        <span class="pr-files">{pr.file_count} files</span>
        <span class="pr-time mono" title={absoluteTime(pr.updated_on)}>
          {relativeTime(pr.updated_on, now)}
        </span>
        <StatusBadge
          status={pr.review_status}
          stage={pr.review_stage}
          risk={pr.risk_effective}
          findings={pr.findings_count}
        />
        {pr.stale && pr.review_status === 'done' && <StaleChip />}
        {pr.draft && <span class="group-chip">Draft</span>}
        {error && <span class="pr-error">{error}</span>}
      </div>

      <div class="pr-actions">
        <ReviewActions
          status={pr.review_status}
          stale={pr.stale}
          pending={pending}
          startedAt={startedAtOf(pr, runningReview)}
          onStart={(force) => onSelfReview(pr, force)}
          onView={() => onViewReport(pr)}
        />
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

      {active && (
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
