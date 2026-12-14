import type { JSX } from 'preact'
import { useCallback, useEffect, useMemo, useState } from 'preact/hooks'
import type {
  PullRequest,
  ReviewFilter,
  RiskFilter,
  RiskLevel,
  ScopeFilter,
  Status,
  TargetFilter,
} from './types'
import { getPullRequests, getStatus, refreshPolls, startReview } from './lib/api'
import { groupPullRequests, repoName, ticketOf } from './lib/payrollGroups'
import { Sidebar } from './components/Sidebar'
import { Topbar } from './components/Topbar'
import { Board } from './components/Board'
import { Report } from './components/Report'

function isUnreviewed(pr: PullRequest): boolean {
  return (
    pr.review_status === 'none' ||
    pr.review_status === 'failed' ||
    pr.review_status === 'parse_failed'
  )
}

/** The release channel a PR targets, by its exact destination branch. */
function targetOf(pr: PullRequest): Exclude<TargetFilter, 'all'> {
  const branch = (pr.destination_branch ?? '').trim().toLowerCase()
  if (branch === 'uat') return 'uat'
  if (branch === 'release') return 'release'
  return 'other'
}

export function App(): JSX.Element {
  const [prs, setPrs] = useState<PullRequest[] | null>(null)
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

  const [report, setReport] = useState<{ repo: string; prId: number } | null>(null)

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const [nextStatus, list] = await Promise.all([getStatus(), getPullRequests()])
      setStatus(nextStatus)
      setPrs(list)
      setError('')
    } catch (caught) {
      setError((caught as Error).message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load(false)
  }, [load])

  const busy =
    Boolean(status?.running_review) ||
    (prs ?? []).some(
      (pr) => pr.review_status === 'queued' || pr.review_status === 'running',
    )

  useEffect(() => {
    const timer = setInterval(() => void load(true), busy ? 3000 : 30000)
    return () => clearInterval(timer)
  }, [busy, load])

  const counts = useMemo(() => {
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

  const repos = useMemo(() => {
    const names = (status?.repos?.length ? status.repos : (prs ?? []).map((pr) => pr.repo)).map(
      repoName,
    )
    return Array.from(new Set(names))
  }, [status, prs])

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

  const groups = useMemo(() => groupPullRequests(visible), [visible])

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
        setReport({ repo: pr.repo, prId: pr.pr_id })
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
      await refreshPolls()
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
        scope={scope}
        review={review}
        risk={risk}
        target={target}
        counts={counts}
        status={status}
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
              repo={report.repo}
              prId={report.prId}
              onBack={() => {
                setReport(null)
                void load(true)
              }}
            />
          </main>
        ) : (
          <>
            <Topbar
              repos={repos}
              repo={repo}
              query={query}
              refreshing={refreshing}
              onRepo={setRepo}
              onQuery={setQuery}
              onRefresh={() => void handleRefresh()}
            />

            <main class="content">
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
                onViewReport={(pr) => setReport({ repo: pr.repo, prId: pr.pr_id })}
                onRetry={() => void load(false)}
              />
            </main>
          </>
        )}
      </div>
    </div>
  )
}
