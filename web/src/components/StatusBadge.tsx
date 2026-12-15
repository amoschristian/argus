import type { JSX } from 'preact'
import type { PullRequest, RiskLevel } from '../types'
import { highestRisk, stageLabel } from '../lib/review'

interface StatusBadgeProps {
  status: string
  stage?: string | null
  risk?: RiskLevel | null
  findings?: number
  /** Adds the separate Stale chip beside the badge. */
  stale?: boolean
}

/**
 * The one status vocabulary for PRs, local branches, groups and run chips:
 * Not reviewed, Queued, <stage>, <Risk> · N findings, Failed.
 */
export function StatusBadge({
  status,
  stage,
  risk,
  findings = 0,
  stale = false,
}: StatusBadgeProps): JSX.Element {
  let badge: JSX.Element
  if (status === 'queued') {
    badge = <span class="badge badge--queued">Queued</span>
  } else if (status === 'running') {
    badge = <span class="badge badge--running is-pulsing">{stageLabel(stage)}</span>
  } else if (status === 'done') {
    const level = risk ?? 'Unknown'
    badge = (
      <span class={`badge badge--${level.toLowerCase()}`}>
        {level} · {findings} {findings === 1 ? 'finding' : 'findings'}
      </span>
    )
  } else if (status === 'failed' || status === 'parse_failed') {
    badge = (
      <span class="badge badge--failed" title={status === 'parse_failed' ? 'Report could not be parsed' : undefined}>
        Failed
      </span>
    )
  } else {
    badge = <span class="badge badge--none">Not reviewed</span>
  }

  if (!stale) return badge
  return (
    <>
      {badge}
      <StaleChip />
    </>
  )
}

export function StaleChip(): JSX.Element {
  return (
    <span class="badge badge--stale" title="New commit since the last review">
      Stale
    </span>
  )
}

/** The combined state of every pull request under one ticket. */
export function GroupStatus({ prs }: { prs: PullRequest[] }): JSX.Element {
  const active = prs.find((pr) => pr.review_status === 'running') ?? prs.find((pr) => pr.review_status === 'queued')
  if (active) {
    return <StatusBadge status={active.review_status} stage={active.review_stage} />
  }
  const done = prs.filter((pr) => pr.review_status === 'done')
  if (done.length > 0) {
    return (
      <StatusBadge
        status="done"
        risk={highestRisk(done.map((pr) => pr.risk_effective))}
        findings={done.reduce((total, pr) => total + pr.findings_count, 0)}
        stale={done.some((pr) => pr.stale)}
      />
    )
  }
  if (prs.some((pr) => pr.review_status === 'failed' || pr.review_status === 'parse_failed')) {
    return <StatusBadge status="failed" />
  }
  return <StatusBadge status="none" />
}
