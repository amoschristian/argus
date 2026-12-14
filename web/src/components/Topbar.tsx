import type { JSX } from 'preact'
import { RefreshCw, Search } from 'lucide-preact'

interface TopbarProps {
  repos: string[]
  repo: string
  query: string
  refreshing: boolean
  onRepo: (repo: string) => void
  onQuery: (query: string) => void
  onRefresh: () => void
}

export function Topbar({
  repos,
  repo,
  query,
  refreshing,
  onRepo,
  onQuery,
  onRefresh,
}: TopbarProps): JSX.Element {
  return (
    <header class="topbar">
      <div class="topbar-title">
        <h1>Pull requests</h1>
      </div>

      <div class="topbar-actions">
        <label class="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={query}
            placeholder="Search"
            autocomplete="off"
            spellcheck={false}
            aria-label="Search"
            onInput={(event) => onQuery((event.target as HTMLInputElement).value)}
          />
        </label>

        <div class="segmented" role="group" aria-label="Repository">
          <button
            type="button"
            class={repo === 'all' ? 'is-active' : ''}
            aria-pressed={repo === 'all'}
            onClick={() => onRepo('all')}
          >
            All
          </button>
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

        <button
          type="button"
          class="icon-button"
          title="Refresh"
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
