import type { JSX } from 'preact'
import {
  BadgeCheck,
  CircleAlert,
  CircleDashed,
  FlaskConical,
  GitBranch,
  GitPullRequest,
  Inbox,
  Info,
  Rocket,
  TriangleAlert,
  Wallet,
} from 'lucide-preact'
import type {
  ReviewFilter,
  RiskFilter,
  RiskLevel,
  ScopeFilter,
  Status,
  TargetFilter,
  TargetKind,
} from '../types'
import { stageLabel } from '../lib/review'
import { absoluteTime, relativeTime, useNow } from '../lib/time'
import { Elapsed } from './Elapsed'
import { BrandMark } from './icons'
import { ProgressBar } from './ProgressSteps'
import { ReviewOptions } from './ReviewOptions'
import { TextSize } from './TextSize'

export interface SidebarCounts {
  all: number
  payroll: number
  unreviewed: number
  reviewed: number
  high: number
  medium: number
  low: number
  uat: number
  release: number
  other: number
  /** Tickets or branches with a review queued or running. */
  reviewing: number
}

export interface ActiveRun {
  label: string
  stage: string
  startedAt: number
  onOpen: () => void
}

interface SidebarProps {
  /** Called after a mode or filter is picked, so a drawer can close itself. */
  onNavigate?: () => void
  mode: TargetKind
  scope: ScopeFilter
  review: ReviewFilter
  risk: RiskFilter
  target: TargetFilter
  /** Null while the list is loading, so the counts shimmer instead of reading 0. */
  counts: SidebarCounts | null
  status: Status | null
  /** The last load failed: the board may be showing stale data. */
  unreachable: boolean
  activeRun: ActiveRun | null
  onMode: (mode: TargetKind) => void
  onScope: (scope: ScopeFilter) => void
  onReview: (review: ReviewFilter) => void
  onRisk: (risk: RiskFilter) => void
  onTarget: (target: TargetFilter) => void
}

interface FilterItem<T> {
  value: T
  label: string
  icon: typeof Inbox
  count: keyof SidebarCounts
}

const SCOPES: Array<FilterItem<ScopeFilter>> = [
  { value: 'all', label: 'All tickets', icon: Inbox, count: 'all' },
  { value: 'payroll', label: 'Payroll', icon: Wallet, count: 'payroll' },
]

const REVIEWS: Array<FilterItem<Exclude<ReviewFilter, 'all'>>> = [
  { value: 'unreviewed', label: 'Unreviewed', icon: CircleDashed, count: 'unreviewed' },
  { value: 'reviewed', label: 'Reviewed', icon: BadgeCheck, count: 'reviewed' },
]

const RISKS: Array<FilterItem<RiskLevel>> = [
  { value: 'High', label: 'High Risk', icon: TriangleAlert, count: 'high' },
  { value: 'Medium', label: 'Medium Risk', icon: CircleAlert, count: 'medium' },
  { value: 'Low', label: 'Low Risk', icon: Info, count: 'low' },
]

const TARGETS: Array<FilterItem<Exclude<TargetFilter, 'all'>>> = [
  { value: 'uat', label: 'UAT', icon: FlaskConical, count: 'uat' },
  { value: 'release', label: 'Release', icon: Rocket, count: 'release' },
  { value: 'other', label: 'Other', icon: GitBranch, count: 'other' },
]

export function Sidebar({
  mode,
  scope,
  review,
  risk,
  target,
  counts,
  status,
  unreachable,
  activeRun,
  onMode,
  onScope,
  onReview,
  onRisk,
  onTarget,
  onNavigate,
}: SidebarProps): JSX.Element {
  return (
    <aside
      class="sidebar"
      onClick={(event) => {
        const target = event.target as HTMLElement
        if (target.closest('.nav-item, .mode-switch button')) onNavigate?.()
      }}
    >
      <div class="brand">
        <span class="brand-link">
          <BrandMark />
          <span class="brand-name">Argus</span>
        </span>
        <TextSize />
      </div>

      <div class="mode-switch" role="group" aria-label="Review target">
        <button
          type="button"
          class={mode === 'pr' ? 'is-active' : ''}
          aria-pressed={mode === 'pr'}
          onClick={() => onMode('pr')}
        >
          <GitPullRequest aria-hidden="true" />
          Pull requests
        </button>
        <button
          type="button"
          class={mode === 'local' ? 'is-active' : ''}
          aria-pressed={mode === 'local'}
          onClick={() => onMode('local')}
        >
          <GitBranch aria-hidden="true" />
          Local branches
        </button>
      </div>

      <nav class="nav" aria-label="Filters">
        {mode === 'pr' && (
          <NavSection label="Scope">
            {SCOPES.map((item) => (
              <NavItem
                key={item.value}
                item={item}
                counts={counts}
                active={scope === item.value}
                onClick={() => onScope(item.value)}
              />
            ))}
          </NavSection>
        )}

        <NavSection label="Review">
          {REVIEWS.map((item) => (
            <NavItem
              key={item.value}
              item={item}
              counts={counts}
              active={review === item.value}
              onClick={() => onReview(review === item.value ? 'all' : item.value)}
            />
          ))}
        </NavSection>

        <NavSection label="Risk">
          {RISKS.map((item) => (
            <NavItem
              key={item.value}
              item={item}
              counts={counts}
              active={risk === item.value}
              onClick={() => onRisk(risk === item.value ? 'all' : item.value)}
            />
          ))}
        </NavSection>

        {mode === 'pr' && (
          <NavSection label="Target">
            {TARGETS.map((item) => (
              <NavItem
                key={item.value}
                item={item}
                counts={counts}
                active={target === item.value}
                onClick={() => onTarget(target === item.value ? 'all' : item.value)}
              />
            ))}
          </NavSection>
        )}
      </nav>

      <footer class="side-foot">
        {status?.review_options?.runner === 'claude' && (
          <ReviewOptions info={status.review_options} />
        )}
        {activeRun && (
          <button type="button" class="run-card" onClick={activeRun.onOpen}>
            <span class="run-card-head">
              <span class="run-card-kicker">Reviewing</span>
              <Elapsed from={activeRun.startedAt} />
            </span>
            <span class="run-card-subject mono" title={activeRun.label}>
              {activeRun.label}
            </span>
            <span class="run-card-stage">{stageLabel(activeRun.stage)}</span>
            <ProgressBar stage={activeRun.stage} status="running" />
          </button>
        )}
        <SyncStatus status={status} unreachable={unreachable} />
      </footer>
    </aside>
  )
}

function NavSection({ label, children }: { label: string; children: JSX.Element[] }): JSX.Element {
  return (
    <div class="nav-section">
      <p class="nav-label">{label}</p>
      <div class="nav-group" role="group" aria-label={label}>
        {children}
      </div>
    </div>
  )
}

function NavItem<T>({
  item,
  counts,
  active,
  onClick,
}: {
  item: FilterItem<T>
  counts: SidebarCounts | null
  active: boolean
  onClick: () => void
}): JSX.Element {
  const Icon = item.icon
  return (
    <button
      type="button"
      class={`nav-item ${active ? 'is-active' : ''}`}
      aria-pressed={active}
      onClick={onClick}
    >
      <Icon aria-hidden="true" />
      {item.label}
      {counts ? (
        <span class="nav-count">{counts[item.count]}</span>
      ) : (
        <span class="nav-count nav-count--loading skel" aria-label="Loading" />
      )}
    </button>
  )
}

/** Synced, poller off, or unreachable: never a green dot that lies. */
function SyncStatus({
  status,
  unreachable,
}: {
  status: Status | null
  unreachable: boolean
}): JSX.Element | null {
  const now = useNow(30000)
  if (unreachable) {
    return (
      <div class="status-line status-line--error" role="status">
        <span class="status-dot" aria-hidden="true" />
        Can&apos;t reach Argus, retrying
      </div>
    )
  }
  if (!status) return null
  if (status.last_poll_at === null) {
    return (
      <div class="status-line status-line--warn" role="status">
        <span class="status-dot" aria-hidden="true" />
        Poller off
      </div>
    )
  }
  const age = relativeTime(status.last_poll_at, now)
  return (
    <div class="status-line" role="status">
      <span class="status-dot" aria-hidden="true" />
      <span title={absoluteTime(status.last_poll_at)}>
        {age === 'now'
          ? 'Synced just now'
          : /^\d+[mhd]$/.test(age)
            ? `Synced ${age} ago`
            : `Synced ${age}`}
      </span>
    </div>
  )
}
