import type { JSX } from 'preact'
import type { SidebarCounts } from './Sidebar'

export interface StatTile {
  key: string
  label: string
  value: keyof SidebarCounts
  active: boolean
  tone?: 'high' | 'running'
  /** No click target when there is nothing to show (no active run). */
  disabledWhenZero?: boolean
  onClick: () => void
}

interface StatsStripProps {
  counts: SidebarCounts | null
  tiles: StatTile[]
}

export function StatsStrip({ counts, tiles }: StatsStripProps): JSX.Element {
  return (
    <div class="stats" role="group" aria-label="Overview">
      {tiles.map((tile) => {
        const value = counts ? counts[tile.value] : null
        return (
          <button
            type="button"
            key={tile.key}
            class={`stat${tile.tone ? ` stat--${tile.tone}` : ''}${tile.active ? ' is-active' : ''}`}
            aria-pressed={tile.active}
            disabled={tile.disabledWhenZero && value === 0}
            onClick={tile.onClick}
          >
            <span class="stat-value">
              {value === null ? <span class="skel skel--pill" aria-hidden="true" /> : value}
            </span>
            <span class="stat-label">{tile.label}</span>
          </button>
        )
      })}
    </div>
  )
}
