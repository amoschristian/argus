import type { JSX } from 'preact'
import { useCallback, useEffect, useMemo, useState } from 'preact/hooks'
import type { PullRequest, Status, StatusFilter } from './types'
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

export function App(): JSX.Element {
  const [prs, setPrs] = useState<PullRequest[] | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)

  const [filter, setFilter] = useState<StatusFilter>('all')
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
    return {
      all: allGroups.length,
      unreviewed: allGroups.filter((group) => group.prs.some(isUnreviewed)).length,
      reviewed: allGroups.filter((group) =>
        group.prs.some((pr) => pr.review_status === 'done'),
      ).length,
      high: allGroups.filter((group) =>
        group.prs.some(
          (pr) => pr.review_status === 'done' && pr.risk_effective === 'High' && !pr.stale,
        ),
      ).length,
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
      if (filter === 'unreviewed' && !isUnreviewed(pr)) return false
      if (filter === 'reviewed' && pr.review_status !== 'done') return false
      if (
        filter === 'high' &&
        !(pr.review_status === 'done' && pr.risk_effective === 'High' && !pr.stale)
      ) {
        return false
      }
      if (repo !== 'all' && repoName(pr.repo) !== repo) return false
      if (!text) return true
      return [pr.title, pr.author, pr.repo, String(pr.pr_id), ticketOf(pr) ?? ''].some((value) =>
        value.toLowerCase().includes(text),
      )
    })
  }, [prs, filter, repo, query])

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
        filter={filter}
        counts={counts}
        status={status}
        onFilter={(next) => {
          setFilter(next)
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
