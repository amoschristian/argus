import type { Finding, RiskLevel } from '../types'

interface Phase {
  stage: string
  label: string
}

/** The runner's five stages, in order. One source for every phase label. */
export const PHASES: Phase[] = [
  { stage: 'fetch', label: 'Fetching' },
  { stage: 'worktree', label: 'Checking out' },
  { stage: 'agent', label: 'Running review' },
  { stage: 'parse', label: 'Parsing' },
  { stage: 'cleanup', label: 'Worktree cleanup' },
]

/** Zero-based phase for a runner stage; -1 while queued or for an unknown stage. */
export function phaseIndex(stage: string | null | undefined): number {
  if (!stage) return -1
  return PHASES.findIndex((phase) => phase.stage === stage)
}

/** Progress in 20% steps: the phase reached so far, not a guess within it. */
export function progressPercent(stageOrStatus: string | null | undefined): number {
  const index = phaseIndex(stageOrStatus)
  return index < 0 ? 0 : (index + 1) * 20
}

/** A runner stage as a phase label, without the `Phase n.` prefix. */
export function stageLabel(stage: string | null | undefined): string {
  const index = phaseIndex(stage)
  return index < 0 ? 'Queued' : PHASES[index].label
}

/** `Phase 3. Running review` — the report's heading copy. */
export function phaseTitle(stage: string | null | undefined): string {
  const index = phaseIndex(stage)
  return index < 0 ? 'Queued' : `Phase ${index + 1}. ${PHASES[index].label}`
}

interface ModelLabel {
  name: string
  effort: string
}

/** Stored model prefixes whose label differs from the fallback title case. */
const MODEL_NAMES: Array<[string, string]> = [
  ['deepseek-v4.1-flash-fast', 'DeepSeek V4.1 Flash Fast'],
  ['deepseek-v4.1-flash', 'DeepSeek V4.1 Flash'],
  ['deepseek-v4-flash', 'DeepSeek V4 Flash'],
  ['muse-ember-1.1', 'Muse Ember 1.1'],
  ['muse-ember', 'Muse Ember'],
  ['claude-opus-5-5', 'Claude Opus 5.5'],
  ['claude-sonnet-5-5', 'Claude Sonnet 5.5'],
  ['claude-haiku-5-5', 'Claude Haiku 5.5'],
  ['claude-sonnet-5', 'Claude Sonnet 5'],
  ['claude-opus', 'Claude Opus'],
]

const MODEL_WORDS: Record<string, string> = {
  deepseek: 'DeepSeek',
  claude: 'Claude',
  sonnet: 'Sonnet',
  opus: 'Opus',
  gpt: 'GPT',
  gemini: 'Gemini',
  muse: 'Muse',
  ember: 'Ember',
}

function modelWord(word: string): string {
  const known = MODEL_WORDS[word.toLowerCase()]
  return known ?? word.charAt(0).toUpperCase() + word.slice(1)
}

/** `commandcode/meta/muse-ember-1.1#high` → `Muse Ember 1.1` + `high`. */
export function formatModel(model: string): ModelLabel {
  const raw = (model || '').trim()
  if (!raw) return { name: 'Unknown model', effort: 'default' }

  const hash = raw.lastIndexOf('#')
  const effort = (hash >= 0 ? raw.slice(hash + 1) : '').trim() || 'default'
  const bare = (hash >= 0 ? raw.slice(0, hash) : raw).trim()

  const lowered = bare.toLowerCase()
  for (const [needle, name] of MODEL_NAMES) {
    if (lowered.includes(needle)) return { name, effort }
  }

  const segments = bare.split('/').filter(Boolean)
  const tail = segments.length ? segments[segments.length - 1] : bare
  const name = tail
    .split(/[-_]+/)
    .filter(Boolean)
    .map(modelWord)
    .join(' ')

  return { name: name || 'Unknown model', effort }
}

const RISK_RANK: Record<string, number> = { High: 3, Medium: 2, Low: 1 }

export function highestRisk(levels: Array<RiskLevel | null>): RiskLevel | null {
  let best: RiskLevel | null = null
  for (const level of levels) {
    if (!level) continue
    if (!best || (RISK_RANK[level] ?? 0) > (RISK_RANK[best] ?? 0)) best = level
  }
  return best
}

/** Severity counts over the normalized findings array. */
export function findingCounts(findings: Finding[] | null): {
  security: number
  critical: number
  major: number
} {
  const counts = { security: 0, critical: 0, major: 0 }
  for (const finding of findings ?? []) {
    const severity = (finding.severity || '').trim().toLowerCase()
    if (severity === 'security') counts.security += 1
    else if (severity === 'critical') counts.critical += 1
    else if (severity === 'major') counts.major += 1
  }
  return counts
}

export function severityTier(severity: string): 'security' | 'critical' | 'major' | 'other' {
  const name = severity.trim().toLowerCase()
  if (name === 'security') return 'security'
  if (name === 'critical') return 'critical'
  if (name === 'major') return 'major'
  return 'other'
}

export function gapTier(status: string): 'covered' | 'partly' | 'missing' | 'other' {
  const name = status.trim().toLowerCase()
  if (name === 'covered') return 'covered'
  if (name === 'partly') return 'partly'
  if (name === 'missing') return 'missing'
  return 'other'
}

export function uatStorageKey(
  repo: string,
  targetId: number | string | null,
  sourceCommit: string,
): string {
  return `argus-uat:${repo}:${targetId ?? 'local'}:${sourceCommit}`
}

export function readChecked(key: string): string[] {
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : []
  } catch {
    return []
  }
}

export function writeChecked(key: string, checked: string[]): void {
  try {
    localStorage.setItem(key, JSON.stringify(checked))
  } catch {
    // storage is optional; ticks simply do not persist
  }
}
