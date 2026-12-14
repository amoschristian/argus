import type { JSX } from 'preact'
import { useEffect, useState } from 'preact/hooks'
import type { Finding, ReviewDetail } from '../types'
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
  const storageKey = uatStorageKey(run.repo, run.pr_id, run.source_commit)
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

export function FindingsPanel({ findings }: { findings: Finding[] }): JSX.Element {
  return (
    <section class="panel">
      <div class="panel-head">
        <h2>Findings</h2>
        <span class="panel-count mono">{findings.length}</span>
      </div>
      {findings.length === 0 ? (
        <p class="findings-empty">No Security, Critical or Major findings</p>
      ) : (
        <ul class="findings-list">
          {findings.map((finding, index) => (
            <FindingRow finding={finding} key={`${finding.file ?? 'process'}:${index}`} />
          ))}
        </ul>
      )}
    </section>
  )
}

function FindingRow({ finding }: { finding: Finding }): JSX.Element {
  const tier = severityTier(finding.severity)
  const location = finding.file
    ? `${finding.file}${finding.lines ? `:${finding.lines}` : ''}`
    : 'process'
  const failureSentences = splitSentences(finding.failure ?? '')
  const fixSentences = splitSentences(finding.fix ?? '')
  return (
    <li class="finding">
      <span class={`sev sev--${tier}`}>{finding.severity || 'Other'}</span>
      <p class="finding-title">{finding.title}</p>
      <p class="finding-location">{location}</p>
      {failureSentences.length > 0 && (
        <div class="finding-failure">
          <SentenceBlocks sentences={failureSentences} />
        </div>
      )}
      {fixSentences.length > 0 && (
        <div class="finding-fix">
          <p class="finding-fix-label">Fix</p>
          <SentenceBlocks sentences={fixSentences} />
        </div>
      )}
    </li>
  )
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

/** Renders backtick spans as <code>; an unmatched backtick stays literal. */
function InlineText({ text }: { text: string }): JSX.Element {
  return (
    <>
      {text.split(/(`[^`]+`)/g).map((part, index) =>
        part.length > 1 && part.startsWith('`') && part.endsWith('`') ? (
          <code key={index}>{part.slice(1, -1)}</code>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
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
    <button type="button" class="button button--small" onClick={() => void copy(text, setCopied)}>
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

async function copy(text: string, done: (copied: boolean) => void): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    done(true)
    return
  } catch {
    // clipboard permission can be absent; fall through to a selection copy
  }
  const area = document.createElement('textarea')
  area.value = text
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  try {
    document.execCommand('copy')
    done(true)
  } finally {
    document.body.removeChild(area)
  }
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
