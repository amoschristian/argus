import type { JSX } from 'preact'
import { useEffect, useState } from 'preact/hooks'
import { elapsed } from '../lib/time'

/** A live m:ss timer for a run that started at `from` (epoch seconds). */
export function Elapsed({ from }: { from: number }): JSX.Element {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  return <span class="elapsed mono">{elapsed(now / 1000 - from)}</span>
}
