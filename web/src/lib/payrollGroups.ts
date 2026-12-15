import type { LocalBranch, PullRequest, RiskLevel, ReviewStatus } from '../types'
import { highestRisk } from './review'
import type { SortKey } from './route'

/**
 * One piece of work, not one pull request. PRODUCT-6010 is open in yuvohub and
 * yuvo-web; the board shows one row for the ticket and both repositories under
 * it. Grouping ported from the Birdeye dashboard, adapted to Argus types.
 */
export interface TicketGroup {
  /** Ticket key when the pull request names one, else "repo#pr_id". */
  key: string
  ticket: string | null
  prs: PullRequest[]
  /** The pull request that names the row: backend first, else the newest. */
  primary: PullRequest
  title: string
  /** ISO timestamp of the newest member. */
  updated_on: string
}

const TICKET = /\b([A-Z][A-Z0-9]{1,9}-\d+)\b/

// The backend names the ticket; the frontend carries the same key.
const REPO_ORDER = ['yuvohub', 'yuvo-web', 'hreasily-yii']

export function repoName(repo: string): string {
  return repo.split('/').pop() ?? repo
}

export function ticketOf(pr: PullRequest): string | null {
  const inTitle = pr.title.match(TICKET)
  if (inTitle) return inTitle[1]
  const inBranch = pr.source_branch.match(TICKET)
  return inBranch ? inBranch[1] : null
}

export function ticketOfBranch(branch: string): string | null {
  const match = branch.match(TICKET)
  return match ? match[1] : null
}

function repoRank(pr: PullRequest): number {
  const rank = REPO_ORDER.indexOf(repoName(pr.repo))
  return rank === -1 ? REPO_ORDER.length : rank
}

function newestFirst(a: PullRequest, b: PullRequest): number {
  return Date.parse(b.updated_on) - Date.parse(a.updated_on)
}

export function groupPullRequests(prs: PullRequest[]): TicketGroup[] {
  const buckets = new Map<string, PullRequest[]>()
  for (const pr of prs) {
    const key = ticketOf(pr) ?? `${pr.repo}#${pr.pr_id}`
    const bucket = buckets.get(key)
    if (bucket) bucket.push(pr)
    else buckets.set(key, [pr])
  }

  const groups: TicketGroup[] = []
  for (const [key, members] of buckets) {
    const ordered = [...members].sort((a, b) => repoRank(a) - repoRank(b) || newestFirst(a, b))
    const primary = ordered[0]
    groups.push({
      key,
      ticket: ticketOf(primary),
      prs: ordered,
      primary,
      title: primary.title,
      updated_on: ordered
        .map((pr) => pr.updated_on)
        .sort((a, b) => Date.parse(b) - Date.parse(a))[0] ?? '',
    })
  }

  return groups.sort(
    (a, b) =>
      Date.parse(b.updated_on) - Date.parse(a.updated_on) ||
      (a.key < b.key ? 1 : a.key > b.key ? -1 : 0),
  )
}

export type GroupState = 'active' | RiskLevel | 'failed' | 'none'

function isActive(status: ReviewStatus): boolean {
  return status === 'queued' || status === 'running'
}

/** The one state that names a group: in flight, else highest risk, else failed, else none. */
export function groupState(prs: PullRequest[]): GroupState {
  if (prs.some((pr) => isActive(pr.review_status))) return 'active'
  const done = prs.filter((pr) => pr.review_status === 'done')
  const risk = highestRisk(done.map((pr) => pr.risk_effective))
  if (risk) return risk
  if (prs.some((pr) => pr.review_status === 'failed' || pr.review_status === 'parse_failed')) {
    return 'failed'
  }
  return 'none'
}

const RISK_ORDER: Record<string, number> = { active: 0, High: 1, Medium: 2, Low: 3 }

function riskRank(state: GroupState): number {
  return RISK_ORDER[state] ?? 4
}

function newest(a: string, b: string): number {
  return Date.parse(b) - Date.parse(a)
}

/** Newest keeps the incoming order; Risk is running, High, Medium, Low, then unreviewed. */
export function sortGroups(groups: TicketGroup[], sort: SortKey): TicketGroup[] {
  if (sort === 'newest') return groups
  return [...groups].sort(
    (a, b) =>
      riskRank(groupState(a.prs)) - riskRank(groupState(b.prs)) ||
      newest(a.updated_on, b.updated_on),
  )
}

export function branchState(branch: LocalBranch): GroupState {
  if (isActive(branch.review_status)) return 'active'
  if (branch.review_status === 'done') return branch.risk_effective ?? 'none'
  if (branch.review_status === 'failed' || branch.review_status === 'parse_failed') return 'failed'
  return 'none'
}

export function sortBranches(branches: LocalBranch[], sort: SortKey): LocalBranch[] {
  return [...branches].sort(
    (a, b) =>
      (sort === 'risk' ? riskRank(branchState(a)) - riskRank(branchState(b)) : 0) ||
      newest(a.updated_on, b.updated_on),
  )
}
