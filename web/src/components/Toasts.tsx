import type { JSX } from 'preact'
import { useEffect } from 'preact/hooks'
import { CircleAlert, CircleCheck, X } from 'lucide-preact'

export interface Toast {
  id: number
  tone: 'success' | 'error'
  title: string
  body?: string
  action?: { label: string; run: () => void }
}

interface ToastsProps {
  toasts: Toast[]
  onDismiss: (id: number) => void
}

const LIFETIME_MS = 12000

export function Toasts({ toasts, onDismiss }: ToastsProps): JSX.Element {
  return (
    <div class="toasts" role="region" aria-label="Notifications">
      {toasts.map((toast) => (
        <ToastItem key={toast.id} toast={toast} onDismiss={onDismiss} />
      ))}
    </div>
  )
}

function ToastItem({
  toast,
  onDismiss,
}: {
  toast: Toast
  onDismiss: (id: number) => void
}): JSX.Element {
  useEffect(() => {
    const timer = setTimeout(() => onDismiss(toast.id), LIFETIME_MS)
    return () => clearTimeout(timer)
  }, [toast.id, onDismiss])

  const Icon = toast.tone === 'success' ? CircleCheck : CircleAlert
  return (
    <div class={`toast toast--${toast.tone}`} role="status">
      <Icon class="toast-icon" aria-hidden="true" />
      <div class="toast-text">
        <p class="toast-title">{toast.title}</p>
        {toast.body && <p class="toast-body">{toast.body}</p>}
      </div>
      {toast.action && (
        <button
          type="button"
          class="button button--small"
          onClick={() => {
            toast.action?.run()
            onDismiss(toast.id)
          }}
        >
          {toast.action.label}
        </button>
      )}
      <button
        type="button"
        class="icon-button toast-close"
        aria-label="Dismiss"
        onClick={() => onDismiss(toast.id)}
      >
        <X aria-hidden="true" />
      </button>
    </div>
  )
}
