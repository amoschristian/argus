import type { JSX } from 'preact'
import type { LocalBranch, PullRequest } from '../types'
import { highestRisk, stageLabel } from '../lib/review'

/** The review state of one pull request, as a status badge. */
export function PrChip({ pr }: { pr: PullRequest }): JSX.Element {
  const stale = pr.stale ? ' · stale' : ''
  if (pr.review_status === 'queued') {
    return <span class="badge badge--queued">Queued</span>
  }
  if (pr.review_status === 'running') {
    return (
      <span class="badge badge--running is-pulsing">
        {stageLabel(pr.review_stage)}
      </span>
    )
  }
  if (pr.review_status === 'done') {
    const risk = pr.risk_effective ?? 'Unknown'
    return (
      <span class={`badge badge--${risk.toLowerCase()}`}>
        {risk} · {pr.major_count} Major{stale}
      </span>
    )
  }
  if (pr.review_status === 'failed') {
    return <span class="badge badge--failed">Failed{stale}</span>
  }
  if (pr.review_status === 'parse_failed') {
    return <span class="badge badge--failed">Parse failed{stale}</span>
  }
  return <span class="badge badge--none">No review{stale}</span>
}

/** The review state of one local branch, as a status badge. */
export function LocalChip({ branch }: { branch: LocalBranch }): JSX.Element {
  const stale = branch.stale ? ' · stale' : ''
  if (branch.review_status === 'queued') {
    return <span class="badge badge--queued">Queued</span>
  }
  if (branch.review_status === 'running') {
    return (
      <span class="badge badge--running is-pulsing">
        {stageLabel(branch.review_stage)}
      </span>
    )
  }
  if (branch.review_status === 'done') {
    const risk = branch.risk_effective ?? 'Unknown'
    const findings = branch.findings_count
    return (
      <span class={`badge badge--${risk.toLowerCase()}`}>
        {risk} · {findings} {findings === 1 ? 'finding' : 'findings'}
        {stale}
      </span>
    )
  }
  if (branch.review_status === 'failed') {
    return <span class="badge badge--failed">Failed{stale}</span>
  }
  if (branch.review_status === 'parse_failed') {
    return <span class="badge badge--failed">Parse failed{stale}</span>
  }
  return <span class="badge badge--none">No review{stale}</span>
}

/** The combined state of every pull request under one ticket. */
export function GroupChip({ prs }: { prs: PullRequest[] }): JSX.Element {
  if (prs.some((pr) => pr.review_status === 'queued' || pr.review_status === 'running')) {
    return <span class="badge badge--running is-pulsing">Reviewing</span>
  }
  const done = prs.filter((pr) => pr.review_status === 'done')
  if (done.length > 0) {
    const risk = highestRisk(done.map((pr) => pr.risk_effective)) ?? 'Unknown'
    const findings = done.reduce((total, pr) => total + pr.findings_count, 0)
    const stale = done.some((pr) => pr.stale) ? ' · stale' : ''
    return (
      <span class={`badge badge--${risk.toLowerCase()}`}>
        {risk} · {findings} {findings === 1 ? 'finding' : 'findings'}
        {stale}
      </span>
    )
  }
  return <span class="badge badge--none">Not reviewed</span>
}
