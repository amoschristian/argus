import type { JSX } from 'preact'
import { createContext } from 'preact'
import { useContext, useEffect, useState } from 'preact/hooks'
import { ChevronRight, Copy, Wrench } from 'lucide-preact'
import type { Finding, ReviewDetail } from '../types'
import { locationUrl } from '../lib/bitbucket'
import { copyText } from '../lib/clipboard'
import { splitSentences } from '../lib/formatText'
import {
  findingCounts,
  gapTier,
  readChecked,
  severityTier,
  uatStorageKey,
  writeChecked,
} from '../lib/review'

export function RiskCard({ run }: { run: ReviewDetail }): JSX.Element {
  const risk = run.risk_effective ?? run.risk_model ?? 'Unknown'
  const counts = findingCounts(run.findings)
  const uat = run.uat ?? []
  const storageKey = uatStorageKey(
    run.repo,
    run.pr_id ?? run.branch ?? run.subject_key,
    run.source_commit,
  )
  const { checked, toggle } = useUat(storageKey)

  return (
    <section class="panel risk-card">
      <div class="risk-left">
        <span class={`risk-badge risk--${risk.toLowerCase()}`}>{risk}</span>
        <p class="risk-counts mono">
          Security {counts.security} · Critical {counts.critical} · Major {counts.major}
        </p>
      </div>
      <div class="risk-body">
        {run.risk_reason && <p class="risk-reason">{run.risk_reason}</p>}
        {uat.length > 0 && (
          <>
            <h2 class="micro-label">UAT</h2>
            <div class="uat-list">
              {uat.map((item) => (
                <label class="uat-item" key={item}>
                  <input
                    type="checkbox"
                    checked={checked.includes(item)}
                    onChange={() => toggle(item)}
                  />
                  <span>{item}</span>
                </label>
              ))}
            </div>
          </>
        )}
      </div>
    </section>
  )
}

type SeverityFilter = 'all' | 'security' | 'critical' | 'major' | 'other'

const SEVERITY_LABELS: Array<{ tier: Exclude<SeverityFilter, 'all'>; label: string }> = [
  { tier: 'security', label: 'Security' },
  { tier: 'critical', label: 'Critical' },
  { tier: 'major', label: 'Major' },
  { tier: 'other', label: 'Other' },
]

/** Where location pills point: Bitbucket for PR runs, plain copy-able pills for local runs. */
interface SourceInfo {
  repo: string
  commit: string
  remote: boolean
}

const SourceContext = createContext<SourceInfo | null>(null)

export function FindingsPanel({
  findings,
  repo,
  commit,
  remote,
}: {
  findings: Finding[]
  repo: string
  commit: string
  remote: boolean
}): JSX.Element {
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set())
  const [severity, setSeverity] = useState<SeverityFilter>('all')
  const toggle = (index: number) =>
    setOpen((current) => {
      const next = new Set(current)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })

  const tierCounts: Record<SeverityFilter, number> = {
    all: findings.length,
    security: 0,
    critical: 0,
    major: 0,
    other: 0,
  }
  for (const finding of findings) tierCounts[severityTier(finding.severity)] += 1
  const chips = SEVERITY_LABELS.filter((item) => tierCounts[item.tier] > 0)
  // Keep original indices so numbering and open state survive filtering.
  const shown = findings
    .map((finding, index) => ({ finding, index }))
    .filter((item) => severity === 'all' || severityTier(item.finding.severity) === severity)
  const allOpen = shown.length > 0 && shown.every((item) => open.has(item.index))

  return (
    <SourceContext.Provider value={{ repo, commit, remote }}>
      <section class="panel">
        <div class="panel-head">
          <h2>Findings</h2>
          <div class="panel-head-side">
            <span class="panel-count mono">{findings.length}</span>
            {shown.length > 0 && (
              <button
                type="button"
                class="button button--ghost button--small"
                onClick={() => {
                  const next = new Set(open)
                  for (const item of shown) {
                    if (allOpen) next.delete(item.index)
                    else next.add(item.index)
                  }
                  setOpen(next)
                }}
              >
                {allOpen ? 'Collapse all' : 'Expand all'}
              </button>
            )}
          </div>
        </div>
        {chips.length > 1 && (
          <div class="sev-filter" role="group" aria-label="Filter findings by severity">
            {[{ tier: 'all' as const, label: 'All' }, ...chips].map((item) => (
              <button
                type="button"
                key={item.tier}
                class={`sev-chip${severity === item.tier ? ' is-active' : ''}`}
                aria-pressed={severity === item.tier}
                onClick={() => setSeverity(item.tier)}
              >
                {item.label}
                <span class="sev-chip-count mono">{tierCounts[item.tier]}</span>
              </button>
            ))}
          </div>
        )}
        {findings.length === 0 ? (
          <p class="findings-empty">No Security, Critical or Major findings</p>
        ) : (
          <ul class="findings-list">
            {shown.map(({ finding, index }) => (
              <FindingRow
                finding={finding}
                index={index}
                open={open.has(index)}
                onToggle={() => toggle(index)}
                key={`${finding.file ?? 'process'}:${index}`}
              />
            ))}
          </ul>
        )}
      </section>
    </SourceContext.Provider>
  )
}

/** One finding as Markdown, ready to paste into a ticket or a PR comment. */
function findingMarkdown(finding: Finding, location: string): string {
  const lines: string[] = [`### ${finding.title || 'Untitled finding'}`, '']
  lines.push(`**${finding.severity || 'Other'}** · \`${location}\``, '')
  const summary = (finding.summary ?? '').trim()
  const rootCause = points(finding.root_cause)
  const when = points(finding.when)
  const impact = points(finding.impact)
  if (summary) lines.push(summary, '')
  else if (finding.failure && rootCause.length === 0) lines.push(finding.failure.trim(), '')
  if (when.length) lines.push('**When**', ...when.map((item) => `- ${item}`), '')
  if (rootCause.length) lines.push('**Root cause**', ...rootCause.map((item, i) => `${i + 1}. ${item}`), '')
  if (impact.length) lines.push('**Impact**', ...impact.map((item) => `- ${item}`), '')
  const fix = (finding.fix ?? '').trim()
  if (fix) lines.push('**Fix**', fix, '')
  return lines.join('\n').trimEnd() + '\n'
}

function CopyFindingButton({ finding, location }: { finding: Finding; location: string }): JSX.Element {
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 1600)
    return () => clearTimeout(timer)
  }, [copied])

  return (
    <button
      type="button"
      class="button button--ghost button--small finding-copy"
      onClick={() => void copyText(findingMarkdown(finding, location)).then(setCopied)}
    >
      <Copy aria-hidden="true" />
      {copied ? 'Copied' : 'Copy as Markdown'}
    </button>
  )
}

function FindingRow({
  finding,
  index,
  open,
  onToggle,
}: {
  finding: Finding
  index: number
  open: boolean
  onToggle: () => void
}): JSX.Element {
  const tier = severityTier(finding.severity)
  const location = finding.file
    ? `${finding.file}${finding.lines ? `:${finding.lines}` : ''}`
    : 'process'
  const summary = (finding.summary ?? '').trim()
  const when = points(finding.when)
  const rootCause = points(finding.root_cause)
  const impact = points(finding.impact)
  const evidence = (finding.evidence ?? '').trim() || (finding.failure ?? '').trim()
  const structured = Boolean(summary || when.length || rootCause.length || impact.length)
  const failureSentences = splitSentences(finding.failure ?? '')
  const evidenceSentences = splitSentences(evidence)
  const fixSentences = splitSentences(finding.fix ?? '')
  const locations = evidenceLocations(evidence)
  // v6 findings carry `path:lines` refs inside Root cause, so the Locations strip
  // would only repeat them. v5 findings have ref-free Root cause and still need it.
  const hasInlineRefs = evidenceLocations(rootCause.join(' ')).length > 0
  return (
    <li class={`finding${open ? ' is-open' : ''}`}>
      <button
        type="button"
        class="finding-toggle"
        aria-expanded={open}
        aria-controls={`finding-body-${index}`}
        onClick={onToggle}
      >
        <span class="finding-num mono">#{index + 1}</span>
        <span class={`sev sev--${tier}`}>{finding.severity || 'Other'}</span>
        <span class="finding-title">{finding.title || 'Untitled finding'}</span>
        <span class="finding-location" title={location}>
          {location}
        </span>
        <ChevronRight class="finding-caret" aria-hidden="true" />
      </button>
      {open && (
        <div class="finding-body" id={`finding-body-${index}`}>
          <div class="finding-tools">
            <CopyFindingButton finding={finding} location={location} />
          </div>
          {structured ? (
            <>
              {summary && (
                <section class="finding-section">
                  <p class="finding-section-label">Summary</p>
                  <p class="finding-summary-text">
                    <InlineText text={summary} />
                  </p>
                </section>
              )}
              {when.length > 0 && (
                <section class="finding-section">
                  <p class="finding-section-title">When does it happen?</p>
                  <ul class="finding-points">
                    {when.map((item, position) => (
                      <li key={position}>
                        <InlineText text={item} />
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {rootCause.length > 0 && (
                <section class="finding-section">
                  <p class="finding-section-title">Root cause</p>
                  <ol class="finding-points">
                    {rootCause.map((item, position) => (
                      <li key={position}>
                        <InlineText text={item} />
                      </li>
                    ))}
                  </ol>
                </section>
              )}
              {impact.length > 0 && (
                <section class="finding-section">
                  <p class="finding-section-title">Impact</p>
                  <ul class="finding-points">
                    {impact.map((item, position) => (
                      <li key={position}>
                        <InlineText text={item} />
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {locations.length > 0 && !hasInlineRefs && (
                <section class="finding-section">
                  <p class="finding-section-label">Locations</p>
                  <p class="finding-locations mono">{locations.join(' · ')}</p>
                </section>
              )}
              {evidenceSentences.length > 0 && (
                <details class="finding-evidence">
                  <summary>Technical evidence</summary>
                  <div class="finding-failure">
                    <SentenceBlocks sentences={evidenceSentences} />
                  </div>
                </details>
              )}
            </>
          ) : (
            failureSentences.length > 0 && (
              <div class="finding-failure">
                <SentenceBlocks sentences={failureSentences} />
              </div>
            )
          )}
          {fixSentences.length > 0 && (
            <div class="finding-fix">
              <p class="finding-fix-label">
                <Wrench aria-hidden="true" />
                Fix
              </p>
              <SentenceBlocks sentences={fixSentences} />
            </div>
          )}
        </div>
      )}
    </li>
  )
}

function points(items: Finding['when']): string[] {
  return (items ?? []).map((item) => item.trim()).filter(Boolean)
}

/**
 * Pulls `path/to/file.ext:line[-line]` references out of evidence prose so they
 * can be shown next to the collapsed technical evidence. Order is first-seen.
 */
function evidenceLocations(text: string): string[] {
  if (!text) return []
  const found = text.match(/[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+:\d+(?:[-,]\d+)*/g)
  if (!found) return []
  return [...new Set(found)]
}

function SentenceBlocks({ sentences }: { sentences: string[] }): JSX.Element {
  return (
    <>
      {sentences.map((sentence, index) => (
        <p class="finding-sentence" key={index}>
          <InlineText text={sentence} />
        </p>
      ))}
    </>
  )
}

/** A path:lines reference: a Bitbucket link for PR runs, a click-to-copy pill otherwise. */
function LocationPill({ text }: { text: string }): JSX.Element {
  const source = useContext(SourceContext)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 1200)
    return () => clearTimeout(timer)
  }, [copied])

  const href = source?.remote ? locationUrl(source.repo, source.commit, text) : null
  if (href) {
    return (
      <a class="finding-loc finding-loc--link" href={href} target="_blank" rel="noreferrer" title="Open in Bitbucket">
        {text}
      </a>
    )
  }
  return (
    <button
      type="button"
      class="finding-loc finding-loc--copy"
      title="Click to copy"
      onClick={() => void copyText(text).then(setCopied)}
    >
      {copied ? 'Copied' : text}
    </button>
  )
}

const LOCATION_SOURCE = String.raw`[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+:\d+(?:[-,]\d+)*`
const LOCATION_EXACT = new RegExp(`^${LOCATION_SOURCE}$`)
const LOCATION_SPLIT = new RegExp(`(${LOCATION_SOURCE})`)

/**
 * Renders backtick spans as highlighted methods/snippets; an unmatched backtick
 * stays literal. Bare `path/file.ext:line` references (which the model writes in
 * parentheses) are lifted into their own location pill so a reader can spot them.
 */
function InlineText({ text }: { text: string }): JSX.Element {
  return (
    <>
      {text.split(/(`[^`]+`)/g).map((part, index) => {
        if (part.length > 1 && part.startsWith('`') && part.endsWith('`')) {
          const inner = part.slice(1, -1)
          return LOCATION_EXACT.test(inner) ? (
            <LocationPill key={`span-${index}`} text={inner} />
          ) : (
            <code key={`span-${index}`}>{inner}</code>
          )
        }
        return (
          <span key={`text-${index}`}>
            {part.split(LOCATION_SPLIT).map((chunk, chunkIndex) =>
              LOCATION_EXACT.test(chunk) ? (
                <LocationPill key={`loc-${index}-${chunkIndex}`} text={chunk} />
              ) : (
                <span key={`txt-${index}-${chunkIndex}`}>{chunk}</span>
              ),
            )}
          </span>
        )
      })}
    </>
  )
}

export function TicketGapsPanel({
  gaps,
}: {
  gaps: Array<{ item: string; status: string }>
}): JSX.Element {
  return (
    <section class="panel">
      <div class="panel-head">
        <h2>Ticket gaps</h2>
      </div>
      <table class="gaps-table">
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {gaps.map((gap, index) => (
            <tr key={`${gap.item}:${index}`}>
              <td data-label="Item">{gap.item}</td>
              <td data-label="Status">
                <span class={`gap gap--${gapTier(gap.status)}`}>{gap.status || 'unknown'}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

export function VerificationPanel({ run }: { run: ReviewDetail }): JSX.Element | null {
  const rows: Array<{ label: string; value: string }> = []
  if (run.tests) rows.push({ label: 'Tests', value: run.tests })
  if (run.not_verified) rows.push({ label: 'Not verified', value: run.not_verified })
  if (rows.length === 0) return null
  return (
    <section class="panel">
      <div class="verification">
        {rows.map((row) => (
          <div class="verify-row" key={row.label}>
            <span class="verify-label">{row.label}</span>
            <span class="verify-value">{row.value}</span>
          </div>
        ))}
      </div>
    </section>
  )
}

export function RawPanel({ text, meta }: { text: string; meta?: string }): JSX.Element {
  return (
    <details class="panel raw">
      <summary>Raw report</summary>
      <div class="raw-body">
        <div class="raw-tools">
          <CopyButton text={text} />
        </div>
        <pre class="raw-text">{text}</pre>
        {meta && <p class="raw-meta mono">{meta}</p>}
      </div>
    </details>
  )
}

function CopyButton({ text }: { text: string }): JSX.Element {
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 1600)
    return () => clearTimeout(timer)
  }, [copied])

  return (
    <button type="button" class="button button--small" onClick={() => void copyText(text).then(setCopied)}>
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

function useUat(storageKey: string): { checked: string[]; toggle: (item: string) => void } {
  const [checked, setChecked] = useState<string[]>(() => readChecked(storageKey))

  useEffect(() => {
    setChecked(readChecked(storageKey))
  }, [storageKey])

  function toggle(item: string) {
    setChecked((current) => {
      const next = current.includes(item)
        ? current.filter((value) => value !== item)
        : [...current, item]
      writeChecked(storageKey, next)
      return next
    })
  }

  return { checked, toggle }
}
