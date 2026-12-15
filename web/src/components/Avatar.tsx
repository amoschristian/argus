import type { JSX } from 'preact'

function hueOf(name: string): number {
  let hash = 0
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) % 360
  return hash
}

export function initials(name: string): string {
  const words = name
    .trim()
    .split(/[\s._-]+/)
    .filter(Boolean)
  if (words.length === 0) return '?'
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase()
  return (words[0][0] + words[words.length - 1][0]).toUpperCase()
}

/** Initials on a hue taken from the name, so one person always looks the same. */
export function Avatar({ name }: { name: string }): JSX.Element {
  return (
    <span class="avatar" style={{ '--hue': String(hueOf(name)) }} title={name} aria-hidden="true">
      {initials(name)}
    </span>
  )
}

export function AvatarStack({ names }: { names: string[] }): JSX.Element | null {
  if (names.length === 0) return null
  return (
    <span class="avatar-stack">
      {names.slice(0, 3).map((name) => (
        <Avatar key={name} name={name} />
      ))}
    </span>
  )
}
