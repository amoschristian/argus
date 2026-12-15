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
export type TargetKind = 'pr' | 'local'

export interface RunningReview {
  review_id: number
  target_kind: TargetKind
  subject_key: string
  repo: string
  pr_id: number | null
  branch: string | null
  base_branch: string | null
  stage: string
  started_at: number
  /** Stored `<model>#<effort>` the run is using, once its effort is resolved. */
  model?: string
}

export interface ReviewOptionsInfo {
  runner: 'claude' | 'opencode'
  models: string[]
  efforts: string[]
  default_model: string
  /** Auto effort turns high above this many changed files (0 = off). */
  auto_high_files: number
  auto_high_lines: number
}

export interface Status {
  ok: boolean
  repos: string[]
  last_poll_at: number | null
  last_poll_changed: number | null
  open_count: number
  running_review: false | RunningReview
  review_options?: ReviewOptionsInfo
}

export interface PullRequest {
  target_kind: 'pr'
  subject_key: string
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

export interface LocalBranch {
  target_kind: 'local'
  subject_key: string
  repo: string
  branch: string
  base_branch: string
  default_base: string
  head_commit: string
  commit_subject: string
  current: boolean
  updated_on: string
  review_status: ReviewStatus
  review_stage: string | null
  risk_effective: RiskLevel | null
  findings_count: number
  critical_count: number
  major_count: number
  reviewed_at: number | null
  stale: boolean
  latest_review_id: number | null
}

export interface ReviewSummary {
  target_kind: TargetKind
  subject_key: string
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
  target_kind: TargetKind
  subject_key: string
  id: number
  repo: string
  pr_id: number | null
  branch: string | null
  base_branch: string | null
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

export interface LocalBranchDetail {
  target_kind: 'local'
  subject_key: string
  repo: string
  branch: string
  base_branch: string
  default_base: string
  head_commit: string
  commit_subject: string
  source_commit: string
  source_branch: string
  destination_branch: string
  updated_on: string
  current: boolean
  review_status: ReviewStatus
  review_stage: string | null
  risk_effective: RiskLevel | null
  findings_count: number
  critical_count: number
  major_count: number
  reviewed_at: number | null
  stale: boolean
  reviews: ReviewSummary[]
  latest_review: ReviewDetail | null
}

export type ReportTarget =
  | { kind: 'pr'; repo: string; prId: number }
  | { kind: 'local'; repo: string; branch: string }

export type ScopeFilter = 'all' | 'payroll'
export type ReviewFilter = 'all' | 'unreviewed' | 'reviewed'
export type RiskFilter = 'all' | RiskLevel
export type TargetFilter = 'all' | 'uat' | 'release' | 'other'
