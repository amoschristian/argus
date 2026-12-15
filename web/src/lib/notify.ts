/** Browser notifications for finished reviews; only used while the tab is hidden. */

function supported(): boolean {
  return typeof window !== 'undefined' && 'Notification' in window
}

/** Ask once, from a user gesture such as starting a review. */
export function requestNotifyPermission(): void {
  if (!supported() || Notification.permission !== 'default') return
  try {
    void Notification.requestPermission()
  } catch {
    // some browsers only accept the callback form; permission stays default
  }
}

export function notifyFinished(title: string, body: string, onClick: () => void): void {
  if (!supported() || !document.hidden || Notification.permission !== 'granted') return
  try {
    const note = new Notification(title, { body, tag: 'argus-review' })
    note.onclick = () => {
      window.focus()
      onClick()
      note.close()
    }
  } catch {
    // constructing a Notification can throw on some mobile browsers
  }
}
