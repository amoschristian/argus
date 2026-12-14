import type { JSX } from 'preact'
import { phaseTitle, progressPercent } from '../lib/review'

interface ProgressProps {
  /** Runner stage from the API; empty means the run is still queued. */
  stage: string | null | undefined
  status: string
}

/** The running panel's heading area: phase reached plus a determinate track. */
export function ProgressSteps({ stage, status }: ProgressProps): JSX.Element {
  const active = status === 'running'
  const label = active ? phaseTitle(stage) : 'Queued'
  const percent = active ? progressPercent(stage) : 0

  return (
    <div class="progress">
      <div class="progress-head">
        <h2 class="progress-phase">{label}</h2>
        <span class="progress-pct mono">{percent}%</span>
      </div>
      <ProgressTrack percent={percent} label={label} />
    </div>
  )
}

/** The board's determinate track, without the phase heading. */
export function ProgressBar({ stage, status }: ProgressProps): JSX.Element {
  const percent = status === 'running' ? progressPercent(stage) : 0
  return <ProgressTrack percent={percent} label="Review progress" />
}

/** Five phases at 20% each: the width is the phase reached, nothing finer. */
function ProgressTrack({ percent, label }: { percent: number; label: string }): JSX.Element {
  return (
    <div
      class="progress-bar"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      aria-label={label}
    >
      <span class="progress-bar-fill" style={{ width: `${percent}%` }} />
    </div>
  )
}
