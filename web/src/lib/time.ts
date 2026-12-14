// Compact relative times, ported from the Birdeye dashboard's utils/time.ts and
// extended to accept the ISO strings Bitbucket returns.

const ISO_RE = /^\d{4}-\d{2}-\d{2}T/

function secondsOf(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined || value === '') return null
  if (typeof value === 'number') return value
  if (ISO_RE.test(value)) {
    const millis = Date.parse(value)
    return Number.isFinite(millis) ? millis / 1000 : null
  }
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

/** "now", "12m", "3h", "2d", "Dec 3" — the board's right-hand time column. */
export function relativeTime(value: string | number | null | undefined, nowSeconds = Date.now() / 1000): string {
  const timestamp = secondsOf(value)
  if (timestamp === null) return '—'
  const diff = nowSeconds - timestamp
  if (diff < 60) return 'now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h`
  if (diff < 7 * 86400) return `${Math.floor(diff / 86400)}d`
  return new Date(timestamp * 1000).toLocaleDateString([], {
    month: 'short',
    day: 'numeric',
  })
}

/** "updated 3h" for prose-adjacent spots; keeps the word out of the data util. */
export function absoluteTime(value: string | number | null | undefined): string {
  const timestamp = secondsOf(value)
  if (timestamp === null) return '—'
  return new Date(timestamp * 1000).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/** Elapsed seconds as m:ss, for the running-review timer. */
export function elapsed(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const minutes = Math.floor(total / 60)
  return `${minutes}:${String(total % 60).padStart(2, '0')}`
}
