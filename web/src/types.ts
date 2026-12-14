// The shapes /api/prs, /api/prs/{repo}/{pr_id} and /api/reviews/{id} return.
// Field names follow argus/main.py exactly.

export type RiskLevel = 'High' | 'Medium' | 'Low'
export type ReviewStatus =
  | 'none'
  | 'queued'
  | 'running'
  | 'done'
  | 'failed'
  | 'parse_failed'

export interface RunningReview {
  review_id: number
  repo: string
  pr_id: number
  stage: string
  started_at: number
}

export interface Status {
  ok: boolean
  repos: string[]
  last_poll_at: number | null
  last_poll_changed: number | null
  open_count: number
  running_review: false | RunningReview
}

export interface PullRequest {
  id: number
  repo: string
  pr_id: number
  title: string
  author: string
  state: string
  payroll: boolean
  draft: boolean
  source_branch: string
  destination_branch: string
  source_commit: string
  url: string
  updated_on: string
  file_count: number
  matched_paths: string[]
  matched_terms: string[]
  reason: string
  jev_payroll: number | null
  created_at: number
  review_status: ReviewStatus
  review_stage: string | null
  risk_effective: RiskLevel | null
  findings_count: number
  critical_count: number
  major_count: number
  reviewed_at: number | null
  stale: boolean
}

export interface ReviewSummary {
  id: number
  source_commit: string
  run_no: number
  status: string
  stage: string
  risk_effective: RiskLevel | null
  findings_count: number
  critical_count: number
  major_count: number
  started_at: number | null
  finished_at: number | null
  model: string
  cost_usd: number | null
  tokens: ReviewTokens | null
}

/** The exact usage opencode reported for a run; absent on historical runs. */
export interface ReviewTokens {
  input: number
  output: number
  reasoning: number
  cache_read: number
  cache_write: number
}

export interface Finding {
  severity: string
  file: string | null
  lines: string | null
  title: string
  failure: string | null
  fix: string | null
  /** Prompt v5 sections; absent on runs written before them. */
  summary?: string | null
  when?: string[] | null
  root_cause?: string[] | null
  impact?: string[] | null
  evidence?: string | null
}

export interface TicketGap {
  item: string
  status: string
}

export interface ReviewDetail {
  id: number
  repo: string
  pr_id: number
  source_commit: string
  run_no: number
  status: string
  stage: string
  prompt_version: number | null
  model: string
  started_at: number | null
  finished_at: number | null
  duration_sec: number | null
  risk_model: RiskLevel | null
  risk_effective: RiskLevel | null
  risk_reason: string | null
  uat: string[] | null
  findings: Finding[] | null
  ticket_gaps: TicketGap[] | null
  tests: string | null
  not_verified: string | null
  cost_usd: number | null
  tokens: ReviewTokens | null
  result_text: string | null
  error: string | null
  created_at: number
}

export interface PullRequestDetail extends PullRequest {
  reviews: ReviewSummary[]
  latest_review: ReviewDetail | null
}

export type ScopeFilter = 'all' | 'payroll'
export type ReviewFilter = 'all' | 'unreviewed' | 'reviewed'
export type RiskFilter = 'all' | RiskLevel
export type TargetFilter = 'all' | 'uat' | 'release' | 'other'
