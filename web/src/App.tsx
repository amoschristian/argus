import type { JSX } from 'preact'
import { useCallback, useEffect, useMemo, useRef, useState } from 'preact/hooks'
import type {
  LocalBranch,
  PullRequest,
  ReportTarget,
  ReviewStatus,
  RiskLevel,
  RunningReview,
  Status,
  TargetFilter,
  TargetKind,
} from './types'
import {
  getLocalBranches,
  getPullRequests,
  getReview,
  getStatus,
  refreshPolls,
  startLocalReview,
  startReview,
} from './lib/api'
import { notifyFinished, requestNotifyPermission } from './lib/notify'
import {
  groupPullRequests,
  repoName,
  sortBranches,
  sortGroups,
  ticketOf,
  ticketOfBranch,
} from './lib/payrollGroups'
import {
  boardRoute,
  goBack,
  navigate,
  reportRoute,
  useRoute,
  type BoardFilters,
} from './lib/route'
import { Sidebar, type ActiveRun, type SidebarCounts } from './components/Sidebar'
import { Topbar } from './components/Topbar'
import { Board } from './components/Board'
import { LocalBoard, isHiddenLocalBranch, localKey } from './components/LocalBoard'
import { Report } from './components/Report'
import { SidebarToggle } from './components/SidebarToggle'
import { StatsStrip, type StatTile } from './components/StatsStrip'
import { FilterBar, type FilterChip } from './components/FilterBar'
import { Toasts, type Toast } from './components/Toasts'

function isUnreviewedStatus(status: ReviewStatus): boolean {
  return status === 'none' || status === 'failed' || status === 'parse_failed'
}

function isUnreviewed(pr: PullRequest): boolean {
  return isUnreviewedStatus(pr.review_status)
}

/** The release channel a PR targets, by its exact destination branch. */
function targetOf(pr: PullRequest): Exclude<TargetFilter, 'all'> {
  const branch = (pr.destination_branch ?? '').trim().toLowerCase()
  if (branch === 'uat') return 'uat'
  if (branch === 'release') return 'release'
  return 'other'
}

function isActiveStatus(status: ReviewStatus): boolean {
  return status === 'queued' || status === 'running'
}

function runTarget(run: RunningReview): ReportTarget {
  return run.target_kind === 'local'
    ? { kind: 'local', repo: run.repo, branch: run.branch ?? '' }
    : { kind: 'pr', repo: run.repo, prId: run.pr_id ?? 0 }
}

function sameTarget(a: ReportTarget | null, b: ReportTarget): boolean {
  if (!a || a.kind !== b.kind || a.repo !== b.repo) return false
  return a.kind === 'pr' && b.kind === 'pr' ? a.prId === b.prId : a.kind === 'local' && b.kind === 'local' && a.branch === b.branch
}

/** Below this width the sidebar is an overlay drawer, not a docked column. */
function isDrawer(): boolean {
  return window.matchMedia('(max-width: 1279px)').matches
}

export function App(): JSX.Element {
  // Wide screens keep the sidebar docked; narrow ones show it as a drawer on demand.
  const [sidebarOpen, setSidebarOpen] = useState(() => !isDrawer())
  const toggleSidebar = () => setSidebarOpen((current) => !current)
  const route = useRoute()
  const mode: TargetKind = route.mode
  const filters = route.filters
  const report = route.report
  const { scope, review, risk, target, query, sort } = filters

  const [prs, setPrs] = useState<PullRequest[] | null>(null)
  const [localBranches, setLocalBranches] = useState<LocalBranch[] | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)

  const [expanded, setExpanded] = useState<string[]>([])
  const [pending, setPending] = useState<Record<string, boolean>>({})
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({})
  const [toasts, setToasts] = useState<Toast[]>([])

  const loadSeq = useRef(0)
  const routeRef = useRef(route)
  routeRef.current = route
  const toastSeq = useRef(0)
  const lastRun = useRef<{ run: RunningReview; label: string } | null>(null)

  const load = useCallback(
    async (silent = false) => {
      const id = ++loadSeq.current
      if (!silent) {
        setLoading(true)
        setError('')
      }
      try {
        if (mode === 'pr') {
          const [nextStatus, list] = await Promise.all([getStatus(), getPullRequests()])
          if (id !== loadSeq.current) return
          setStatus(nextStatus)
          setPrs(list)
        } else {
          const [nextStatus, list] = await Promise.all([getStatus(), getLocalBranches()])
          if (id !== loadSeq.current) return
          setStatus(nextStatus)
          setLocalBranches(list)
        }
        if (id === loadSeq.current) setError('')
      } catch (caught) {
        if (id === loadSeq.current) setError((caught as Error).message)
      } finally {
        if (id === loadSeq.current) setLoading(false)
      }
    },
    [mode],
  )

  // Switching between pull requests and local branches starts the board afresh.
  useEffect(() => {
    setExpanded([])
    setActionErrors({})
    setError('')
    setLoading(true)
  }, [mode])

  useEffect(() => {
    void load(false)
  }, [load])

  useEffect(() => {
    const timer = setInterval(() => void load(true), 30000)
    return () => clearInterval(timer)
  }, [load])

  function runLabel(run: RunningReview): string {
    if (run.target_kind === 'local') return run.branch ?? repoName(run.repo)
    const pr = (prs ?? []).find((item) => item.repo === run.repo && item.pr_id === run.pr_id)
    return (pr && ticketOf(pr)) || `${repoName(run.repo)} #${run.pr_id}`
  }

  const runningReview = status && status.running_review ? status.running_review : null
  const runningLabel = runningReview ? runLabel(runningReview) : ''

  useEffect(() => {
    document.title = runningReview ? `● Reviewing ${runningLabel} · Argus` : 'Argus'
    return () => {
      document.title = 'Argus'
    }
  }, [runningReview ? runningReview.review_id : 0, runningLabel])

  function pushToast(toast: Omit<Toast, 'id'>) {
    toastSeq.current += 1
    const id = toastSeq.current
    setToasts((current) => [...current.slice(-3), { ...toast, id }])
  }

  const dismissToast = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id))
  }, [])

  // A run that was in flight and no longer is has finished; ask the API how it ended.
  useEffect(() => {
    if (!status) return
    const current = status.running_review || null
    const previous = lastRun.current
    if (previous && (!current || current.review_id !== previous.run.review_id)) {
      void announceFinished(previous.run, previous.label)
    }
    lastRun.current = current ? { run: current, label: runLabel(current) } : null
  }, [status])

  async function announceFinished(run: RunningReview, label: string) {
    let detail
    try {
      detail = await getReview(run.review_id)
    } catch {
      return
    }
    const where = runTarget(run)
    const open = () => navigate(reportRoute(where))
    if (detail.status === 'done') {
      const count = detail.findings?.length ?? 0
      const level = detail.risk_effective ?? detail.risk_model ?? 'Unknown'
      const summary = `${level} · ${count} ${count === 1 ? 'finding' : 'findings'}`
      notifyFinished('Review finished', `${label} · ${summary}`, open)
      const current = routeRef.current
      if (!document.hidden && sameTarget(current.report, where)) return
      pushToast({
        tone: 'success',
        title: 'Review finished',
        body: `${label} · ${summary}`,
        action: { label: 'View report', run: open },
      })
    } else if (detail.status === 'failed' || detail.status === 'parse_failed') {
      notifyFinished('Review failed', label, open)
      pushToast({
        tone: 'error',
        title: 'Review failed',
        body: label,
        action: { label: 'View report', run: open },
      })
    }
  }

  const prCounts = useMemo<SidebarCounts | null>(() => {
    if (prs === null) return null
    const allGroups = groupPullRequests(prs)
    const riskCount = (level: RiskLevel) =>
      allGroups.filter((group) =>
        group.prs.some(
          (pr) => pr.review_status === 'done' && pr.risk_effective === level && !pr.stale,
        ),
      ).length
    const targetCount = (kind: Exclude<TargetFilter, 'all'>) =>
      allGroups.filter((group) => group.prs.some((pr) => targetOf(pr) === kind)).length
    return {
      all: allGroups.length,
      payroll: allGroups.filter((group) => group.prs.some((pr) => pr.payroll)).length,
      unreviewed: allGroups.filter((group) => group.prs.some(isUnreviewed)).length,
      reviewed: allGroups.filter((group) =>
        group.prs.some((pr) => pr.review_status === 'done'),
      ).length,
      high: riskCount('High'),
      medium: riskCount('Medium'),
      low: riskCount('Low'),
      uat: targetCount('uat'),
      release: targetCount('release'),
      other: targetCount('other'),
      reviewing: allGroups.filter((group) =>
        group.prs.some((pr) => isActiveStatus(pr.review_status)),
      ).length,
    }
  }, [prs])

  const allLocalBranches = useMemo(
    () => (localBranches ?? []).filter((branch) => !isHiddenLocalBranch(branch.branch)),
    [localBranches],
  )

  const localCounts = useMemo<SidebarCounts | null>(() => {
    if (localBranches === null) return null
    const branches = allLocalBranches
    const riskCount = (level: RiskLevel) =>
      branches.filter(
        (branch) =>
          branch.review_status === 'done' &&
          branch.risk_effective === level &&
          !branch.stale,
      ).length
    return {
      all: branches.length,
      payroll: 0,
      unreviewed: branches.filter((branch) => isUnreviewedStatus(branch.review_status)).length,
      reviewed: branches.filter((branch) => branch.review_status === 'done').length,
      high: riskCount('High'),
      medium: riskCount('Medium'),
      low: riskCount('Low'),
      uat: 0,
      release: 0,
      other: 0,
      reviewing: branches.filter((branch) => isActiveStatus(branch.review_status)).length,
    }
  }, [localBranches, allLocalBranches])

  const counts = mode === 'pr' ? prCounts : localCounts

  const localRepos = useMemo(() => {
    const names = (
      status?.repos?.length
        ? status.repos
        : (localBranches ?? []).map((branch) => branch.repo)
    ).map(repoName)
    return Array.from(new Set(names))
  }, [status, localBranches])

  const repos = useMemo(() => {
    if (mode === 'local') return localRepos
    const names = (status?.repos?.length ? status.repos : (prs ?? []).map((pr) => pr.repo)).map(
      repoName,
    )
    return Array.from(new Set(names))
  }, [mode, status, prs, localRepos])

  // Local mode always shows exactly one repository; the URL may name it or leave it out.
  const repo =
    mode === 'local'
      ? localRepos.includes(filters.repo)
        ? filters.repo
        : (localRepos[0] ?? '')
      : filters.repo

  const visible = useMemo(() => {
    const text = query.trim().toLowerCase()
    return (prs ?? []).filter((pr) => {
      if (scope === 'payroll' && !pr.payroll) return false
      if (review === 'unreviewed' && !isUnreviewed(pr)) return false
      if (review === 'reviewed' && pr.review_status !== 'done') return false
      if (
        risk !== 'all' &&
        !(pr.review_status === 'done' && pr.risk_effective === risk && !pr.stale)
      ) {
        return false
      }
      if (target !== 'all' && targetOf(pr) !== target) return false
      if (repo !== 'all' && repoName(pr.repo) !== repo) return false
      if (!text) return true
      return [pr.title, pr.author, pr.repo, String(pr.pr_id), ticketOf(pr) ?? ''].some((value) =>
        value.toLowerCase().includes(text),
      )
    })
  }, [prs, scope, review, risk, target, repo, query])

  const visibleLocal = useMemo(() => {
    const text = query.trim().toLowerCase()
    const matching = allLocalBranches.filter((branch) => {
      if (review === 'unreviewed' && !isUnreviewedStatus(branch.review_status)) return false
      if (review === 'reviewed' && branch.review_status !== 'done') return false
      if (
        risk !== 'all' &&
        !(branch.review_status === 'done' && branch.risk_effective === risk && !branch.stale)
      ) {
        return false
      }
      if (repoName(branch.repo) !== repo) return false
      if (!text) return true
      return [
        branch.branch,
        branch.base_branch,
        branch.default_base,
        branch.repo,
        branch.head_commit,
        ticketOfBranch(branch.branch) ?? '',
      ].some((value) => value.toLowerCase().includes(text))
    })
    return sortBranches(matching, sort)
  }, [allLocalBranches, review, risk, repo, query, sort])

  const groups = useMemo(() => sortGroups(groupPullRequests(visible), sort), [visible, sort])

  // Filters and search replace the history entry; leaving a report pushes one.
  function updateFilters(patch: Partial<BoardFilters>) {
    navigate(boardRoute(mode, { ...filters, repo, ...patch }), { replace: !report })
  }

  function clearFilters() {
    updateFilters({
      scope: 'all',
      review: 'all',
      risk: 'all',
      target: 'all',
      query: '',
      repo: mode === 'pr' ? 'all' : repo,
    })
  }

  function handleMode(next: TargetKind) {
    if (next === mode && !report) return
    navigate(boardRoute(next))
  }

  function openReport(next: ReportTarget) {
    navigate(reportRoute(next))
  }

  function toggleGroup(key: string) {
    setExpanded((current) =>
      current.includes(key) ? current.filter((value) => value !== key) : [...current, key],
    )
  }

  async function handleSelfReview(pr: PullRequest, force: boolean) {
    const key = `${pr.repo}:${pr.pr_id}`
    setPending((current) => ({ ...current, [key]: true }))
    setActionErrors((current) => {
      const next = { ...current }
      delete next[key]
      return next
    })
    requestNotifyPermission()
    try {
      const result = await startReview(pr.repo, pr.pr_id, force)
      if (result.status === 200) {
        openReport({ kind: 'pr', repo: pr.repo, prId: pr.pr_id })
      } else {
        await load(true)
      }
    } catch (caught) {
      setActionErrors((current) => ({ ...current, [key]: (caught as Error).message }))
    } finally {
      setPending((current) => ({ ...current, [key]: false }))
    }
  }

  async function handleLocalSelfReview(branch: LocalBranch, force: boolean) {
    const key = localKey(branch.repo, branch.branch)
    const base = branch.default_base || branch.base_branch
    if (!base) {
      setActionErrors((current) => ({
        ...current,
        [key]: 'No base branch available to start a review.',
      }))
      return
    }
    setPending((current) => ({ ...current, [key]: true }))
    setActionErrors((current) => {
      const next = { ...current }
      delete next[key]
      return next
    })
    requestNotifyPermission()
    try {
      const result = await startLocalReview(branch.repo, branch.branch, base, force)
      if (result.status === 200) {
        openReport({ kind: 'local', repo: branch.repo, branch: branch.branch })
      } else {
        await load(true)
      }
    } catch (caught) {
      setActionErrors((current) => ({ ...current, [key]: (caught as Error).message }))
    } finally {
      setPending((current) => ({ ...current, [key]: false }))
    }
  }

  async function handleRefresh() {
    setRefreshing(true)
    try {
      if (mode === 'pr') {
        await refreshPolls()
      }
      await load(true)
    } catch (caught) {
      setError((caught as Error).message)
    } finally {
      setRefreshing(false)
    }
  }

  function handleBack() {
    goBack(boardRoute(mode))
    void load(true)
  }

  // Keyboard: / focuses search, Esc clears it or leaves a report, r refreshes.
  const keyHandler = useRef<(event: KeyboardEvent) => void>(() => undefined)
  keyHandler.current = (event) => {
    if (event.metaKey || event.ctrlKey || event.altKey) return
    const element = event.target as HTMLElement | null
    const typing =
      element !== null &&
      (element.tagName === 'INPUT' ||
        element.tagName === 'TEXTAREA' ||
        element.tagName === 'SELECT' ||
        element.isContentEditable)
    if (event.key === 'Escape') {
      if (typing) {
        if (element && element.matches('[data-search]')) {
          if (query) updateFilters({ query: '' })
          else element.blur()
        }
        return
      }
      if (sidebarOpen && isDrawer()) setSidebarOpen(false)
      else if (report) handleBack()
      else if (query) updateFilters({ query: '' })
      return
    }
    if (typing || report) return
    if (event.key === '/') {
      event.preventDefault()
      document.querySelector<HTMLInputElement>('input[data-search]')?.focus()
    } else if (event.key === 'r' && !refreshing) {
      void handleRefresh()
    }
  }
  useEffect(() => {
    const listener = (event: KeyboardEvent) => keyHandler.current(event)
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  }, [])

  const filterChips: FilterChip[] = []
  if (mode === 'pr' && scope !== 'all') {
    filterChips.push({ key: 'scope', label: 'Payroll', onRemove: () => updateFilters({ scope: 'all' }) })
  }
  if (review !== 'all') {
    filterChips.push({
      key: 'review',
      label: review === 'unreviewed' ? 'Unreviewed' : 'Reviewed',
      onRemove: () => updateFilters({ review: 'all' }),
    })
  }
  if (risk !== 'all') {
    filterChips.push({ key: 'risk', label: `${risk} risk`, onRemove: () => updateFilters({ risk: 'all' }) })
  }
  if (mode === 'pr' && target !== 'all') {
    filterChips.push({
      key: 'target',
      label: target === 'uat' ? 'UAT' : target === 'release' ? 'Release' : 'Other target',
      onRemove: () => updateFilters({ target: 'all' }),
    })
  }
  if (mode === 'pr' && repo !== 'all') {
    filterChips.push({ key: 'repo', label: repo, onRemove: () => updateFilters({ repo: 'all' }) })
  }
  if (query.trim()) {
    filterChips.push({
      key: 'query',
      label: `\u201c${query.trim()}\u201d`,
      onRemove: () => updateFilters({ query: '' }),
    })
  }

  const unit = mode === 'pr' ? ['ticket', 'tickets'] : ['branch', 'branches']
  const shownCount = mode === 'pr' ? groups.length : visibleLocal.length
  const listLoaded = mode === 'pr' ? prs !== null : localBranches !== null
  const summary = listLoaded ? `${shownCount} ${shownCount === 1 ? unit[0] : unit[1]}` : null

  const noScopedFilter = scope === 'all' && review === 'all' && risk === 'all' && target === 'all'
  const tiles: StatTile[] = [
    {
      key: 'all',
      label: mode === 'pr' ? 'Open tickets' : 'Branches',
      value: 'all',
      active: noScopedFilter,
      onClick: () => updateFilters({ scope: 'all', review: 'all', risk: 'all', target: 'all' }),
    },
    {
      key: 'unreviewed',
      label: 'Awaiting review',
      value: 'unreviewed',
      active: review === 'unreviewed',
      onClick: () => updateFilters({ review: review === 'unreviewed' ? 'all' : 'unreviewed' }),
    },
    {
      key: 'high',
      label: 'High risk',
      value: 'high',
      tone: 'high',
      active: risk === 'High',
      onClick: () => updateFilters({ risk: risk === 'High' ? 'all' : 'High' }),
    },
    {
      key: 'reviewing',
      label: 'Reviewing now',
      value: 'reviewing',
      tone: 'running',
      active: false,
      disabledWhenZero: true,
      onClick: () => {
        if (runningReview) openReport(runTarget(runningReview))
      },
    },
  ]

  const activeRun: ActiveRun | null = runningReview
    ? {
        label: runningLabel,
        stage: runningReview.stage,
        startedAt: runningReview.started_at,
        onOpen: () => openReport(runTarget(runningReview)),
      }
    : null

  // A failed poll only replaces the board when there is nothing to show yet.
  const boardError = error && !listLoaded ? error : ''

  return (
    <div class={`shell${sidebarOpen ? ' sidebar-open' : ' sidebar-closed'}`}>
      {sidebarOpen && (
        <div class="sidebar-backdrop" aria-hidden="true" onClick={() => setSidebarOpen(false)} />
      )}
      <Sidebar
        onNavigate={() => {
          if (isDrawer()) setSidebarOpen(false)
        }}
        mode={mode}
        scope={scope}
        review={review}
        risk={risk}
        target={target}
        counts={counts}
        status={status}
        unreachable={Boolean(error)}
        activeRun={activeRun}
        onMode={handleMode}
        onScope={(next) => updateFilters({ scope: next })}
        onReview={(next) => updateFilters({ review: next })}
        onRisk={(next) => updateFilters({ risk: next })}
        onTarget={(next) => updateFilters({ target: next })}
      />

      <div class="workspace">
        {report ? (
          <main class="content">
            <Report
              key={
                report.kind === 'pr'
                  ? `pr:${report.repo}:${report.prId}`
                  : `local:${report.repo}:${report.branch}`
              }
              target={report}
              onBack={handleBack}
              menu={<SidebarToggle open={sidebarOpen} onToggle={toggleSidebar} />}
            />
          </main>
        ) : (
          <>
            <Topbar
              menu={<SidebarToggle open={sidebarOpen} onToggle={toggleSidebar} />}
              title={mode === 'pr' ? 'Pull requests' : 'Local branches'}
              searchPlaceholder={mode === 'local' ? 'Search branches' : 'Search'}
              repos={repos}
              repo={repo}
              showAll={mode === 'pr'}
              query={query}
              refreshing={refreshing}
              sort={sort}
              onSort={(next) => updateFilters({ sort: next })}
              onRepo={(next) => updateFilters({ repo: next })}
              onQuery={(next) => updateFilters({ query: next })}
              onRefresh={() => void handleRefresh()}
            />

            <div class="board-head">
              <StatsStrip counts={counts} tiles={tiles} />
              <FilterBar summary={summary} chips={filterChips} onClearAll={clearFilters} />
            </div>

            <main class="content">
              {mode === 'pr' ? (
                <Board
                  groups={groups}
                  expanded={expanded}
                  pending={pending}
                  actionErrors={actionErrors}
                  runningReview={runningReview}
                  loading={loading}
                  error={boardError}
                  totalPrs={prs?.length ?? 0}
                  filterLabels={filterChips.map((chip) => chip.label)}
                  onClearFilters={clearFilters}
                  onToggle={toggleGroup}
                  onSelfReview={(pr, force) => void handleSelfReview(pr, force)}
                  onViewReport={(pr) => openReport({ kind: 'pr', repo: pr.repo, prId: pr.pr_id })}
                  onRetry={() => void load(false)}
                />
              ) : (
                <LocalBoard
                  branches={visibleLocal}
                  pending={pending}
                  actionErrors={actionErrors}
                  runningReview={runningReview}
                  loading={loading}
                  error={boardError}
                  totalBranches={allLocalBranches.length}
                  filterLabels={filterChips.map((chip) => chip.label)}
                  onClearFilters={clearFilters}
                  onSelfReview={(branch, force) => void handleLocalSelfReview(branch, force)}
                  onViewReport={(branch) =>
                    openReport({ kind: 'local', repo: branch.repo, branch: branch.branch })
                  }
                  onRetry={() => void load(false)}
                />
              )}
            </main>
          </>
        )}
      </div>

      <Toasts toasts={toasts} onDismiss={dismissToast} />
    </div>
  )
}
