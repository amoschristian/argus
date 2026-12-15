import { useEffect, useState } from 'preact/hooks'
import type {
  ReportTarget,
  ReviewFilter,
  RiskFilter,
  ScopeFilter,
  TargetFilter,
  TargetKind,
} from '../types'

export type SortKey = 'newest' | 'risk'

export interface BoardFilters {
  scope: ScopeFilter
  review: ReviewFilter
  risk: RiskFilter
  target: TargetFilter
  /** `all` or a repository short name; local mode resolves `all` to the first repo. */
  repo: string
  query: string
  sort: SortKey
}

export interface Route {
  mode: TargetKind
  filters: BoardFilters
  report: ReportTarget | null
  /** `?run=` on a report: the review run to show instead of the latest. */
  run: number | null
}

export function defaultFilters(): BoardFilters {
  return { scope: 'all', review: 'all', risk: 'all', target: 'all', repo: 'all', query: '', sort: 'newest' }
}

export function boardRoute(mode: TargetKind, filters: BoardFilters = defaultFilters()): Route {
  return { mode, filters, report: null, run: null }
}

export function reportRoute(report: ReportTarget, run: number | null = null): Route {
  return {
    mode: report.kind,
    filters: defaultFilters(),
    report,
    run,
  }
}

function oneOf<T extends string>(value: string | null, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback
}

function decode(value: string): string {
  try {
    return decodeURIComponent(value)
  } catch {
    return value
  }
}

export function parseHash(hash: string): Route {
  const raw = hash.startsWith('#') ? hash.slice(1) : hash
  const queryAt = raw.indexOf('?')
  const path = queryAt >= 0 ? raw.slice(0, queryAt) : raw
  const params = new URLSearchParams(queryAt >= 0 ? raw.slice(queryAt + 1) : '')
  const segments = path.split('/').filter(Boolean)
  const mode: TargetKind = segments[0] === 'local' ? 'local' : 'pr'

  const runParam = Number(params.get('run'))
  const run = Number.isInteger(runParam) && runParam > 0 ? runParam : null

  if (segments[0] === 'prs' && segments.length >= 4) {
    const prId = Number(segments[segments.length - 1])
    if (Number.isInteger(prId) && prId > 0) {
      const repo = segments.slice(1, -1).map(decode).join('/')
      return reportRoute({ kind: 'pr', repo, prId }, run)
    }
  }
  if (segments[0] === 'local' && segments.length === 3) {
    return reportRoute({ kind: 'local', repo: decode(segments[1]), branch: decode(segments[2]) }, run)
  }

  const filters: BoardFilters = {
    scope: mode === 'pr' ? oneOf(params.get('scope'), ['all', 'payroll'] as const, 'all') : 'all',
    review: oneOf(params.get('review'), ['all', 'unreviewed', 'reviewed'] as const, 'all'),
    risk: oneOf(params.get('risk'), ['all', 'High', 'Medium', 'Low'] as const, 'all'),
    target:
      mode === 'pr' ? oneOf(params.get('target'), ['all', 'uat', 'release', 'other'] as const, 'all') : 'all',
    repo: params.get('repo') || 'all',
    query: params.get('q') ?? '',
    sort: oneOf(params.get('sort'), ['newest', 'risk'] as const, 'newest'),
  }
  return boardRoute(mode, filters)
}

export function buildHash(route: Route): string {
  if (route.report) {
    const query = route.run ? `?run=${route.run}` : ''
    if (route.report.kind === 'pr') {
      const repo = route.report.repo.split('/').map(encodeURIComponent).join('/')
      return `#/prs/${repo}/${route.report.prId}${query}`
    }
    return `#/local/${encodeURIComponent(route.report.repo)}/${encodeURIComponent(route.report.branch)}${query}`
  }
  const defaults = defaultFilters()
  const { filters } = route
  const params = new URLSearchParams()
  if (route.mode === 'pr') {
    if (filters.scope !== defaults.scope) params.set('scope', filters.scope)
    if (filters.target !== defaults.target) params.set('target', filters.target)
  }
  if (filters.review !== defaults.review) params.set('review', filters.review)
  if (filters.risk !== defaults.risk) params.set('risk', filters.risk)
  if (filters.repo !== defaults.repo) params.set('repo', filters.repo)
  if (filters.query) params.set('q', filters.query)
  if (filters.sort !== defaults.sort) params.set('sort', filters.sort)
  const query = params.toString()
  return `#/${route.mode === 'pr' ? 'prs' : 'local'}${query ? `?${query}` : ''}`
}

const ROUTE_EVENT = 'argus:route'

/**
 * Filters and search replace the current entry so they do not flood history;
 * opening a report pushes, so Back returns to the board with the same filters.
 */
export function navigate(route: Route, options: { replace?: boolean } = {}): void {
  const hash = buildHash(route)
  if (hash === location.hash) return
  if (options.replace) history.replaceState(history.state, '', hash)
  else history.pushState({ internal: true }, '', hash)
  window.dispatchEvent(new Event(ROUTE_EVENT))
}

/** Back to the board: pop our own entry when we pushed it, else replace. */
export function goBack(fallback: Route): void {
  if (history.state && history.state.internal) history.back()
  else navigate(fallback, { replace: true })
}

export function useRoute(): Route {
  const [hash, setHash] = useState(() => location.hash)
  useEffect(() => {
    const sync = () => setHash(location.hash)
    window.addEventListener('hashchange', sync)
    window.addEventListener('popstate', sync)
    window.addEventListener(ROUTE_EVENT, sync)
    return () => {
      window.removeEventListener('hashchange', sync)
      window.removeEventListener('popstate', sync)
      window.removeEventListener(ROUTE_EVENT, sync)
    }
  }, [])
  return parseHash(hash)
}
