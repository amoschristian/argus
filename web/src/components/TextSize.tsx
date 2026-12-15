import type { JSX } from 'preact'
import { TEXT_SIZES, stepTextSize, useTextSize } from '../lib/textSize'

/** Smaller / larger interface text, saved in this browser. */
export function TextSize(): JSX.Element {
  const size = useTextSize()
  return (
    <div class="text-size" role="group" aria-label="Text size">
      <button
        type="button"
        class="text-size-small"
        title={`Smaller text (${size}%)`}
        aria-label="Smaller text"
        disabled={size <= TEXT_SIZES[0]}
        onClick={() => stepTextSize(-1)}
      >
        A
      </button>
      <button
        type="button"
        class="text-size-large"
        title={`Larger text (${size}%)`}
        aria-label="Larger text"
        disabled={size >= TEXT_SIZES[TEXT_SIZES.length - 1]}
        onClick={() => stepTextSize(1)}
      >
        A
      </button>
    </div>
  )
}
