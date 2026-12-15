import { useEffect, useState } from 'preact/hooks'
import type { ReviewOptionsInfo } from '../types'

export type ReviewEffort = 'auto' | 'low' | 'medium' | 'high'

export interface ReviewChoice {
  /** Null = the server's default model. */
  model: string | null
  effort: ReviewEffort
}

const STORAGE_KEY = 'argus.reviewOptions'
const EFFORTS: ReviewEffort[] = ['auto', 'low', 'medium', 'high']
const DEFAULT_CHOICE: ReviewChoice = { model: null, effort: 'auto' }

export const MODEL_LABELS: Record<string, string> = {
  'claude-opus-5-5': 'Opus 5.5',
  'claude-sonnet-5-5': 'Sonnet 5.5',
  'claude-haiku-5-5': 'Haiku 5.5',
}

export const EFFORT_LABELS: Record<ReviewEffort, string> = {
  auto: 'Auto',
  low: 'Low',
  medium: 'Medium',
  high: 'High',
}

function load(): ReviewChoice {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null')
    const effort = EFFORTS.includes(raw?.effort) ? (raw.effort as ReviewEffort) : 'auto'
    const model = typeof raw?.model === 'string' && raw.model ? raw.model : null
    return { model, effort }
  } catch {
    return DEFAULT_CHOICE
  }
}

let current: ReviewChoice = load()
const listeners = new Set<(choice: ReviewChoice) => void>()

/** The saved choice, read by every start, re-run and retry call. */
export function getReviewChoice(): ReviewChoice {
  return current
}

export function setReviewChoice(next: ReviewChoice): void {
  current = next
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // private mode or full storage: the choice still applies for this session
  }
  listeners.forEach((listener) => listener(next))
}

export function useReviewChoice(): ReviewChoice {
  const [choice, setChoice] = useState(current)
  useEffect(() => {
    listeners.add(setChoice)
    return () => {
      listeners.delete(setChoice)
    }
  }, [])
  return choice
}

let offered: string[] | null = null

/** The models the server offers, so a stale saved model is not sent. */
export function registerOfferedModels(info: ReviewOptionsInfo): void {
  offered = info.models
}

/** The request fields for the saved choice; a stale model is dropped for the default. */
export function reviewRequestOptions(): { model?: string; effort: ReviewEffort } {
  const { model, effort } = current
  const known = offered === null || (model !== null && offered.includes(model))
  return model && known ? { model, effort } : { effort }
}
