import { useEffect, useState } from 'preact/hooks'

/** Root font-size steps, in percent of the browser default (16px). */
export const TEXT_SIZES = [100, 112.5, 125, 150, 175, 200] as const
const DEFAULT_SIZE = 125
const STORAGE_KEY = 'argus.textSize'

function load(): number {
  try {
    const raw = Number(localStorage.getItem(STORAGE_KEY))
    return (TEXT_SIZES as readonly number[]).includes(raw) ? raw : DEFAULT_SIZE
  } catch {
    return DEFAULT_SIZE
  }
}

let current = load()
const listeners = new Set<(size: number) => void>()

function apply(size: number): void {
  document.documentElement.style.fontSize = `${size}%`
}

/** Called once at startup so the saved size is in place before first paint. */
export function applyTextSize(): void {
  apply(current)
}

export function stepTextSize(direction: 1 | -1): void {
  const index = (TEXT_SIZES as readonly number[]).indexOf(current)
  const next = TEXT_SIZES[Math.min(TEXT_SIZES.length - 1, Math.max(0, index + direction))]
  if (next === current) return
  current = next
  apply(current)
  try {
    localStorage.setItem(STORAGE_KEY, String(current))
  } catch {
    // storage is optional; the size simply resets on reload
  }
  listeners.forEach((listener) => listener(current))
}

export function useTextSize(): number {
  const [size, setSize] = useState(current)
  useEffect(() => {
    listeners.add(setSize)
    return () => {
      listeners.delete(setSize)
    }
  }, [])
  return size
}
