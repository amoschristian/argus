import type { JSX } from 'preact'
import {
  BadgeCheck,
  CircleAlert,
  CircleDashed,
  FlaskConical,
  GitBranch,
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
} from '../types'
import { absoluteTime, relativeTime } from '../lib/time'
import { BrandMark } from './icons'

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
}

interface SidebarProps {
  scope: ScopeFilter
  review: ReviewFilter
  risk: RiskFilter
  target: TargetFilter
  counts: SidebarCounts
  status: Status | null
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
  scope,
  review,
  risk,
  target,
  counts,
  status,
  onScope,
  onReview,
  onRisk,
  onTarget,
}: SidebarProps): JSX.Element {
  return (
    <aside class="sidebar">
      <div class="brand">
        <BrandMark />
        <span class="brand-name">Argus</span>
      </div>

      <nav class="nav" aria-label="Filters">
        <div class="nav-group" role="group" aria-label="Scope">
          {SCOPES.map((item) => {
            const Icon = item.icon
            return (
              <button
                type="button"
                key={item.value}
                class={`nav-item ${scope === item.value ? 'is-active' : ''}`}
                aria-pressed={scope === item.value}
                onClick={() => onScope(item.value)}
              >
                <Icon aria-hidden="true" />
                {item.label}
                <span class="nav-count">{counts[item.count]}</span>
              </button>
            )
          })}
        </div>

        <div class="nav-divider" aria-hidden="true" />

        <div class="nav-group" role="group" aria-label="Review">
          {REVIEWS.map((item) => {
            const Icon = item.icon
            const active = review === item.value
            return (
              <button
                type="button"
                key={item.value}
                class={`nav-item ${active ? 'is-active' : ''}`}
                aria-pressed={active}
                onClick={() => onReview(active ? 'all' : item.value)}
              >
                <Icon aria-hidden="true" />
                {item.label}
                <span class="nav-count">{counts[item.count]}</span>
              </button>
            )
          })}
        </div>

        <div class="nav-divider" aria-hidden="true" />

        <div class="nav-group" role="group" aria-label="Risk">
          {RISKS.map((item) => {
            const Icon = item.icon
            const active = risk === item.value
            return (
              <button
                type="button"
                key={item.value}
                class={`nav-item ${active ? 'is-active' : ''}`}
                aria-pressed={active}
                onClick={() => onRisk(active ? 'all' : item.value)}
              >
                <Icon aria-hidden="true" />
                {item.label}
                <span class="nav-count">{counts[item.count]}</span>
              </button>
            )
          })}
        </div>

        <div class="nav-divider" aria-hidden="true" />

        <div class="nav-group" role="group" aria-label="Target">
          {TARGETS.map((item) => {
            const Icon = item.icon
            const active = target === item.value
            return (
              <button
                type="button"
                key={item.value}
                class={`nav-item ${active ? 'is-active' : ''}`}
                aria-pressed={active}
                onClick={() => onTarget(active ? 'all' : item.value)}
              >
                <Icon aria-hidden="true" />
                {item.label}
                <span class="nav-count">{counts[item.count]}</span>
              </button>
            )
          })}
        </div>
      </nav>

      {status && (
        <footer class="side-foot">
          <div class="status-line">
            <span class="status-dot" aria-hidden="true" />
            <span class="mono" title={absoluteTime(status.last_poll_at)}>
              {relativeTime(status.last_poll_at)}
            </span>
          </div>
        </footer>
      )}
    </aside>
  )
}
