import type { JSX } from 'preact'
import { BadgeCheck, CircleDashed, Inbox, TriangleAlert } from 'lucide-preact'
import type { Status, StatusFilter } from '../types'
import { absoluteTime, relativeTime } from '../lib/time'
import { BrandMark } from './icons'

export interface SidebarCounts {
  all: number
  unreviewed: number
  reviewed: number
  high: number
}

interface SidebarProps {
  filter: StatusFilter
  counts: SidebarCounts
  status: Status | null
  onFilter: (filter: StatusFilter) => void
}

const ITEMS: Array<{ value: StatusFilter; label: string; icon: typeof Inbox }> = [
  { value: 'all', label: 'All tickets', icon: Inbox },
  { value: 'unreviewed', label: 'Unreviewed', icon: CircleDashed },
  { value: 'reviewed', label: 'Reviewed', icon: BadgeCheck },
  { value: 'high', label: 'High risk', icon: TriangleAlert },
]

export function Sidebar({ filter, counts, status, onFilter }: SidebarProps): JSX.Element {
  return (
    <aside class="sidebar">
      <div class="brand">
        <BrandMark />
        <span class="brand-name">Argus</span>
      </div>

      <nav class="nav" aria-label="Status">
        {ITEMS.map((item) => {
          const Icon = item.icon
          return (
            <button
              type="button"
              key={item.value}
              class={`nav-item ${filter === item.value ? 'is-active' : ''}`}
              aria-pressed={filter === item.value}
              onClick={() => onFilter(item.value)}
            >
              <Icon aria-hidden="true" />
              {item.label}
              <span class="nav-count">{counts[item.value]}</span>
            </button>
          )
        })}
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
