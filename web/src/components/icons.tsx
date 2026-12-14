import type { JSX } from 'preact'

export function BrandMark(): JSX.Element {
  return (
    <svg class="brand-mark" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M2.6 12C5.2 7.9 8.4 5.9 12 5.9s6.8 2 9.4 6.1c-2.6 4.1-5.8 6.1-9.4 6.1S5.2 16.1 2.6 12Z"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        stroke-linejoin="round"
      />
      <circle cx="12" cy="12" r="2.7" fill="none" stroke="currentColor" stroke-width="1.5" />
    </svg>
  )
}
