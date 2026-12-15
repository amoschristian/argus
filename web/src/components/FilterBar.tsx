import type { JSX } from 'preact'
import { X } from 'lucide-preact'

export interface FilterChip {
  key: string
  label: string
  onRemove: () => void
}

interface FilterBarProps {
  /** `12 tickets`, or null while the list is still loading. */
  summary: string | null
  chips: FilterChip[]
  onClearAll: () => void
}

export function FilterBar({ summary, chips, onClearAll }: FilterBarProps): JSX.Element {
  return (
    <div class="filter-bar">
      <span class="filter-summary" aria-live="polite">
        {summary ?? <span class="skel skel--pill" aria-hidden="true" />}
      </span>
      {chips.map((chip) => (
        <button
          type="button"
          class="filter-chip"
          key={chip.key}
          onClick={chip.onRemove}
          aria-label={`Remove filter: ${chip.label}`}
        >
          {chip.label}
          <X aria-hidden="true" />
        </button>
      ))}
      {chips.length > 0 && (
        <button type="button" class="filter-clear" onClick={onClearAll}>
          Clear all
        </button>
      )}
    </div>
  )
}
