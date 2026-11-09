/**
 * Confirmations and reversible actions only. Nothing a designer must ACT on ever lives in a
 * toast — a message that disappears is not how you tell someone their work was not recorded.
 *
 * One at a time: a new toast replaces the old one rather than stacking.
 */
let host: HTMLElement | null = null
let timer = 0

/**
 * 10s, raised from 2.4s on 2026-08-22 after watching a real session: several of these carry a
 * reason a designer needs to READ — which stylesheet could not be read, what a capture could
 * not see, why a pick was refused — and two and a half seconds is not long enough to finish
 * a sentence, let alone act on one. The module rule above still holds: nothing that must be
 * ACTED on lives here. This only buys time to read the ones that explain something.
 */
export const TOAST_MS = 10000

/** Called by the pick controller once its overlay exists, so toasts share the shadow root. */
export function mountToasts(layer: HTMLElement): void {
  host = layer
}

/**
 * Take down ONE toast, if it is still the one showing. For a refusal ("these two overlap"):
 * it describes a state, and once that state is gone the sentence is about nothing.
 */
export function dismissToast(message: string): void {
  if (host?.firstElementChild?.textContent !== message) return
  window.clearTimeout(timer)
  host.replaceChildren()
}

/** Take down whatever toast is showing. True when there was one. */
export function clearToast(): boolean {
  if (host === null || host.firstElementChild === null) return false
  window.clearTimeout(timer)
  host.replaceChildren()
  return true
}

export function showToast(message: string): void {
  if (host === null) return
  window.clearTimeout(timer)
  host.replaceChildren()
  const node = document.createElement('div')
  node.className = 'toast surface'
  node.setAttribute('role', 'status')
  node.setAttribute('aria-live', 'polite')
  node.textContent = message
  host.appendChild(node)
  timer = window.setTimeout(() => host?.replaceChildren(), TOAST_MS)
}
