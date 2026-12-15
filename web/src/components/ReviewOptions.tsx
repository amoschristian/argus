import type { JSX } from 'preact'
import type { ReviewOptionsInfo } from '../types'
import {
  EFFORT_LABELS,
  MODEL_LABELS,
  registerOfferedModels,
  setReviewChoice,
  useReviewChoice,
  type ReviewEffort,
} from '../lib/reviewOptions'

function modelLabel(id: string): string {
  return MODEL_LABELS[id] ?? id
}

/** Model and effort for the next review run; saved in this browser. */
export function ReviewOptions({ info }: { info: ReviewOptionsInfo }): JSX.Element {
  const choice = useReviewChoice()
  registerOfferedModels(info)
  const model = choice.model && info.models.includes(choice.model) ? choice.model : info.default_model
  const threshold = info.auto_high_files
  const hint =
    choice.effort === 'auto'
      ? threshold > 0
        ? `Medium, high above ${threshold} files`
        : 'Medium'
      : null

  return (
    <div class="review-options">
      <p class="nav-label">Review with</p>
      <label class="review-options-row">
        <span>Model</span>
        <select
          value={model}
          aria-label="Review model"
          onChange={(event) =>
            setReviewChoice({ ...choice, model: (event.target as HTMLSelectElement).value })
          }
        >
          {info.models.map((id) => (
            <option key={id} value={id}>
              {modelLabel(id)}
            </option>
          ))}
        </select>
      </label>
      <label class="review-options-row">
        <span>Effort</span>
        <select
          value={choice.effort}
          aria-label="Review effort"
          onChange={(event) =>
            setReviewChoice({
              ...choice,
              effort: (event.target as HTMLSelectElement).value as ReviewEffort,
            })
          }
        >
          {(['auto', 'low', 'medium', 'high'] as const).map((effort) => (
            <option key={effort} value={effort}>
              {EFFORT_LABELS[effort]}
            </option>
          ))}
        </select>
      </label>
      {hint && <p class="review-options-hint">{hint}</p>}
    </div>
  )
}
