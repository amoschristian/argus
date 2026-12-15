import type { JSX } from 'preact'
import { Inbox, SearchX } from 'lucide-preact'

interface EmptyStateProps {
  /** Nothing exists at all (as opposed to everything being filtered out). */
  empty: boolean
  emptyTitle: string
  emptyText?: string
  filterLabels: string[]
  onClear: () => void
}

export function EmptyState({
  empty,
  emptyTitle,
  emptyText,
  filterLabels,
  onClear,
}: EmptyStateProps): JSX.Element {
  if (empty) {
    return (
      <div class="state">
        <Inbox class="state-icon" aria-hidden="true" />
        <p class="state-title">{emptyTitle}</p>
        {emptyText && <p class="state-text">{emptyText}</p>}
      </div>
    )
  }
  return (
    <div class="state">
      <SearchX class="state-icon" aria-hidden="true" />
      <p class="state-title">No results</p>
      <p class="state-text">
        {filterLabels.length > 0
          ? `Nothing matches ${filterLabels.join(' · ')}.`
          : 'Nothing matches the current filters.'}
      </p>
      {filterLabels.length > 0 && (
        <button type="button" class="button" onClick={onClear}>
          Clear filters
        </button>
      )}
    </div>
  )
}
