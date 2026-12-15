import type { JSX } from 'preact'
import { PanelLeft } from 'lucide-preact'

/** Shows or hides the sidebar; on narrow screens the sidebar is a drawer. */
export function SidebarToggle({
  open,
  onToggle,
}: {
  open: boolean
  onToggle: () => void
}): JSX.Element {
  return (
    <button
      type="button"
      class="icon-button sidebar-toggle"
      aria-label={open ? 'Hide filters' : 'Show filters'}
      aria-expanded={open}
      title={open ? 'Hide filters' : 'Show filters'}
      onClick={onToggle}
    >
      <PanelLeft aria-hidden="true" />
    </button>
  )
}
