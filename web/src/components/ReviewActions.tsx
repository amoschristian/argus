import type { JSX } from 'preact'
import type { ReviewStatus } from '../types'
import { Elapsed } from './Elapsed'

interface ReviewActionsProps {
  status: ReviewStatus
  stale: boolean
  pending: boolean
  /** False when there is nothing to review against (a local branch without a base). */
  canStart?: boolean
  /** Epoch seconds the in-flight run started, when known. */
  startedAt?: number
  /** Start a run; `force` re-runs even when a finished run exists for the commit. */
  onStart: (force: boolean) => void
  onView: () => void
}

/**
 * One action set for every reviewable row:
 * none -> Self-review; running -> View progress; done -> View report + Re-run;
 * stale -> Re-review + View report; failed -> Retry + View report.
 */
export function ReviewActions({
  status,
  stale,
  pending,
  canStart = true,
  startedAt = 0,
  onStart,
  onView,
}: ReviewActionsProps): JSX.Element {
  const blocked = pending || !canStart

  if (status === 'queued' || status === 'running') {
    return (
      <button type="button" class="button button--primary button--small" onClick={onView}>
        View progress
        {startedAt > 0 && <Elapsed from={startedAt} />}
      </button>
    )
  }

  if (status === 'done' && !stale) {
    return (
      <>
        <button type="button" class="button button--small" onClick={onView}>
          View report
        </button>
        <button
          type="button"
          class="button button--ghost button--small"
          disabled={blocked}
          onClick={() => onStart(true)}
        >
          Re-run
        </button>
      </>
    )
  }

  if (status === 'done') {
    return (
      <>
        <button
          type="button"
          class="button button--primary button--small"
          title="New commit since the last review"
          disabled={blocked}
          onClick={() => onStart(false)}
        >
          Re-review
        </button>
        <button type="button" class="button button--ghost button--small" onClick={onView}>
          View report
        </button>
      </>
    )
  }

  if (status === 'failed' || status === 'parse_failed') {
    return (
      <>
        <button
          type="button"
          class="button button--primary button--small"
          disabled={blocked}
          onClick={() => onStart(true)}
        >
          Retry
        </button>
        <button type="button" class="button button--ghost button--small" onClick={onView}>
          View report
        </button>
      </>
    )
  }

  return (
    <button
      type="button"
      class="button button--primary button--small"
      disabled={blocked}
      onClick={() => onStart(false)}
    >
      Self-review
    </button>
  )
}
