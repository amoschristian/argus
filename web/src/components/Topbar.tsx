import type { JSX } from 'preact'
import { RefreshCw, Search } from 'lucide-preact'
import type { SortKey } from '../lib/route'

interface TopbarProps {
  /** Sidebar toggle, shown before the title. */
  menu?: JSX.Element
  title: string
  searchPlaceholder?: string
  repos: string[]
  repo: string
  showAll?: boolean
  query: string
  refreshing: boolean
  sort: SortKey
  onSort: (sort: SortKey) => void
  onRepo: (repo: string) => void
  onQuery: (query: string) => void
  onRefresh: () => void
}

export function Topbar({
  menu,
  title,
  searchPlaceholder = 'Search',
  repos,
  repo,
  showAll = true,
  query,
  refreshing,
  sort,
  onSort,
  onRepo,
  onQuery,
  onRefresh,
}: TopbarProps): JSX.Element {
  return (
    <header class="topbar">
      <div class="topbar-title">
        {menu}
        <h1>{title}</h1>
      </div>

      <div class="topbar-actions">
        <label class="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={query}
            placeholder={searchPlaceholder}
            autocomplete="off"
            spellcheck={false}
            aria-label="Search"
            data-search
            onInput={(event) => onQuery((event.target as HTMLInputElement).value)}
          />
          {!query && (
            <kbd class="search-hint" aria-hidden="true">
              /
            </kbd>
          )}
        </label>

        <div class="segmented" role="group" aria-label="Repository">
          {showAll && (
            <button
              type="button"
              class={repo === 'all' ? 'is-active' : ''}
              aria-pressed={repo === 'all'}
              onClick={() => onRepo('all')}
            >
              All
            </button>
          )}
          {repos.map((name) => (
            <button
              type="button"
              key={name}
              class={repo === name ? 'is-active' : ''}
              aria-pressed={repo === name}
              onClick={() => onRepo(name)}
            >
              {name}
            </button>
          ))}
        </div>

        <div class="segmented" role="group" aria-label="Sort">
          {(['newest', 'risk'] as const).map((key) => (
            <button
              type="button"
              key={key}
              class={sort === key ? 'is-active' : ''}
              aria-pressed={sort === key}
              onClick={() => onSort(key)}
            >
              {key === 'newest' ? 'Newest' : 'Risk'}
            </button>
          ))}
        </div>

        <button
          type="button"
          class="icon-button"
          title="Refresh (r)"
          aria-label="Refresh"
          disabled={refreshing}
          onClick={onRefresh}
        >
          <RefreshCw class={refreshing ? 'is-spinning' : undefined} aria-hidden="true" />
        </button>
      </div>
    </header>
  )
}
