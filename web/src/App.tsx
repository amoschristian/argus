import type { JSX } from 'preact'
import { useCallback, useEffect, useMemo, useRef, useState } from 'preact/hooks'
import type {
  LocalBranch,
  PullRequest,
  ReportTarget,
  ReviewFilter,
  ReviewStatus,
  RiskFilter,
  RiskLevel,
  ScopeFilter,
  Status,
  TargetFilter,
  TargetKind,
} from './types'
import {
  getLocalBranches,
  getPullRequests,
  getStatus,
  refreshPolls,
  startLocalReview,
  startReview,
} from './lib/api'
import { groupPullRequests, repoName, ticketOf, ticketOfBranch } from './lib/payrollGroups'
import { Sidebar, type SidebarCounts } from './components/Sidebar'
import { Topbar } from './components/Topbar'
import { Board } from './components/Board'
import { LocalBoard, isHiddenLocalBranch, localKey } from './components/LocalBoard'
import { Report } from './components/Report'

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

export function App(): JSX.Element {
  const [mode, setMode] = useState<TargetKind>('pr')
  const [prs, setPrs] = useState<PullRequest[] | null>(null)
  const [localBranches, setLocalBranches] = useState<LocalBranch[] | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)

  const [scope, setScope] = useState<ScopeFilter>('all')
  const [review, setReview] = useState<ReviewFilter>('all')
  const [risk, setRisk] = useState<RiskFilter>('all')
  const [target, setTarget] = useState<TargetFilter>('all')
  const [repo, setRepo] = useState('all')
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState<string[]>([])
  const [pending, setPending] = useState<Record<string, boolean>>({})
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({})

  const [report, setReport] = useState<ReportTarget | null>(null)
  const loadSeq = useRef(0)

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

  useEffect(() => {
    void load(false)
  }, [load])

  useEffect(() => {
    const timer = setInterval(() => void load(true), 30000)
    return () => clearInterval(timer)
  }, [load])

  const prCounts = useMemo<SidebarCounts>(() => {
    const allGroups = groupPullRequests(prs ?? [])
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
    }
  }, [prs])

  const allLocalBranches = useMemo(
    () => (localBranches ?? []).filter((branch) => !isHiddenLocalBranch(branch.branch)),
    [localBranches],
  )

  const localCounts = useMemo<SidebarCounts>(() => {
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
    }
  }, [allLocalBranches])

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

  useEffect(() => {
    if (mode !== 'local') return
    if (localRepos.length === 0) {
      if (repo !== '') setRepo('')
      return
    }
    if (repo === 'all' || !localRepos.includes(repo)) {
      setRepo(localRepos[0])
    }
  }, [mode, localRepos, repo])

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
    return allLocalBranches.filter((branch) => {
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
  }, [allLocalBranches, review, risk, repo, query])

  const groups = useMemo(() => groupPullRequests(visible), [visible])

  function handleMode(next: TargetKind) {
    if (next === mode) return
    loadSeq.current += 1
    setMode(next)
    setReport(null)
    setScope('all')
    setReview('all')
    setRisk('all')
    setTarget('all')
    setRepo(next === 'local' ? (localRepos[0] ?? '') : 'all')
    setQuery('')
    setExpanded([])
    setPending({})
    setActionErrors({})
    setError('')
    setLoading(true)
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
    try {
      const result = await startReview(pr.repo, pr.pr_id, force)
      if (result.status === 200) {
        setReport({ kind: 'pr', repo: pr.repo, prId: pr.pr_id })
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
    try {
      const result = await startLocalReview(branch.repo, branch.branch, base, force)
      if (result.status === 200) {
        setReport({ kind: 'local', repo: branch.repo, branch: branch.branch })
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

  return (
    <div class="shell">
      <Sidebar
        mode={mode}
        scope={scope}
        review={review}
        risk={risk}
        target={target}
        counts={counts}
        status={status}
        onMode={handleMode}
        onScope={(next) => {
          setScope(next)
          setReport(null)
        }}
        onReview={(next) => {
          setReview(next)
          setReport(null)
        }}
        onRisk={(next) => {
          setRisk(next)
          setReport(null)
        }}
        onTarget={(next) => {
          setTarget(next)
          setReport(null)
        }}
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
              onBack={() => {
                setReport(null)
                void load(true)
              }}
            />
          </main>
        ) : (
          <>
            <Topbar
              title={mode === 'pr' ? 'Pull requests' : 'Local branches'}
              searchPlaceholder={mode === 'local' ? 'Search branches' : 'Search'}
              repos={repos}
              repo={repo}
              showAll={mode === 'pr'}
              query={query}
              refreshing={refreshing}
              onRepo={setRepo}
              onQuery={setQuery}
              onRefresh={() => void handleRefresh()}
            />

            <main class="content">
              {mode === 'pr' ? (
                <Board
                  groups={groups}
                  expanded={expanded}
                  pending={pending}
                  actionErrors={actionErrors}
                  runningReview={status ? status.running_review : null}
                  loading={loading}
                  error={error}
                  totalPrs={prs?.length ?? 0}
                  onToggle={toggleGroup}
                  onSelfReview={(pr, force) => void handleSelfReview(pr, force)}
                  onViewReport={(pr) => setReport({ kind: 'pr', repo: pr.repo, prId: pr.pr_id })}
                  onRetry={() => void load(false)}
                />
              ) : (
                <LocalBoard
                  branches={visibleLocal}
                  pending={pending}
                  actionErrors={actionErrors}
                  runningReview={status ? status.running_review : null}
                  loading={loading}
                  error={error}
                  totalBranches={allLocalBranches.length}
                  onSelfReview={(branch, force) => void handleLocalSelfReview(branch, force)}
                  onViewReport={(branch) =>
                    setReport({ kind: 'local', repo: branch.repo, branch: branch.branch })
                  }
                  onRetry={() => void load(false)}
                />
              )}
            </main>
          </>
        )}
      </div>
    </div>
  )
}
