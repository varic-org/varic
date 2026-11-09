/**
 * WHEN a DevTools recording captures, now that nobody presses Capture.
 *
 * Selecting DevTools and then pressing Capture for every recording was a press too many.
 * The PRESS stays the opt-in — the baseline sweep freezes the customer's page (107.6ms on
 * github.com, 782.6ms at 6x CPU) and taking it uninvited on panel
 * open was removed on 2026-08-26; nothing here re-arms without the button. What changes is
 * everything after the press: edits are noticed and captured without a second one.
 *
 * TWO SIGNALS, BECAUSE THE TWO EDITS ARE VISIBLE DIFFERENTLY (`changeSignal.ts`):
 *  - `element.style` edits rewrite the style ATTRIBUTE — a MutationObserver sees them for free.
 *  - rule edits touch only the CSSOM, which fires nothing — a cheap fingerprint poll reads
 *    them, and only on pages whose declaration count keeps the poll cheap. §6.6: a sweep is
 *    "acceptable for a button press, fatal for anything polling", so the poll is budgeted and
 *    a page over budget polls NOTHING — its rule edits land with the next style-attribute
 *    signal, or with the flush the panel's deactivating press runs.
 *
 * THE CAPTURE ITSELF IS THE EXPENSIVE SWEEP, so when it runs is the whole design:
 *  - DEBOUNCED: ~1s after the LAST change, so a burst of tweaks costs one sweep, not five.
 *  - BOUNDED (maxWait): a page whose own scripts animate inline styles resets the debounce
 *    forever; the first signal starts a clock that fires regardless, so a real edit on a
 *    noisy page is never starved.
 *  - COOLED DOWN: never two captures closer than `cooldownMs`, so a noisy page cannot buy a
 *    main-thread freeze per second.
 *
 * Superseding is NOT here: `runCapture` already replaces the previous capture's entries per
 * §6.4 ("it replaces, never stacks"). This module only decides when to call it.
 *
 * PURE OF DOM AND CLOCK. Everything environmental is injected, which is what lets vitest (node
 * environment, no MutationObserver, no rAF) drive every timing rule below.
 */

export interface AutoCaptureDeps {
  /** Run one capture. Must not reject — the caller owns its own error channel. */
  capture(): Promise<void>
  /** Start the DOM signal source; returns its teardown. See changeSignal.observeStyleAttributes. */
  observe(signal: () => void): () => void
  /**
   * The rule-edit poll: true when the sheets moved since last asked. `null` disables the poll
   * (a page over the declaration budget — see changeSignal.sheetCheckFor).
   */
  checkSheets: (() => boolean) | null
  debounceMs?: number
  maxWaitMs?: number
  cooldownMs?: number
  pollMs?: number
  now?(): number
  schedule?(fn: () => void, ms: number): unknown
  cancel?(timer: unknown): void
}

export interface AutoCapture {
  start(): void
  stop(): void
  running(): boolean
}

export const DEBOUNCE_MS = 1000
export const MAX_WAIT_MS = 4000
export const COOLDOWN_MS = 4000
export const POLL_MS = 2000

export function createAutoCapture(deps: AutoCaptureDeps): AutoCapture {
  const debounceMs = deps.debounceMs ?? DEBOUNCE_MS
  const maxWaitMs = deps.maxWaitMs ?? MAX_WAIT_MS
  const cooldownMs = deps.cooldownMs ?? COOLDOWN_MS
  const pollMs = deps.pollMs ?? POLL_MS
  const now = deps.now ?? (() => Date.now())
  const schedule = deps.schedule ?? ((fn: () => void, ms: number) => setTimeout(fn, ms))
  const cancel = deps.cancel ?? ((timer: unknown) => clearTimeout(timer as number))

  let running = false
  let capturing = false
  /** A signal arrived while a capture was sweeping — re-arm when it finishes. */
  let dirty = false
  let teardown: (() => void) | null = null
  let fireTimer: unknown = null
  let pollTimer: unknown = null
  let firstSignalAt: number | null = null
  /** When the last capture ENDED. Seeded so the first one owes no cooldown. */
  let lastEnd = -Infinity

  function clearFire(): void {
    if (fireTimer !== null) cancel(fireTimer)
    fireTimer = null
  }

  function arm(at: number): void {
    // The debounce trails the LAST signal; maxWait counts from the FIRST of the burst; the
    // cooldown floors both. `min` then `max`: the earlier of "settled" and "waited long
    // enough", but never inside the cooldown.
    const first = firstSignalAt ?? at
    const byMaxWait = Math.max(0, first + maxWaitMs - at)
    const byCooldown = Math.max(0, lastEnd + cooldownMs - at)
    clearFire()
    fireTimer = schedule(fire, Math.max(Math.min(debounceMs, byMaxWait), byCooldown))
  }

  function signal(): void {
    if (!running) return
    if (capturing) {
      // Not dropped: our own overlay mutations are filtered upstream, so a signal here is a
      // real edit made while the sweep ran. It re-arms the moment the capture ends.
      dirty = true
      return
    }
    const at = now()
    if (firstSignalAt === null) firstSignalAt = at
    arm(at)
  }

  function fire(): void {
    fireTimer = null
    if (!running || capturing) return
    firstSignalAt = null
    capturing = true
    const done = (): void => {
      capturing = false
      lastEnd = now()
      if (!running || !dirty) return
      dirty = false
      firstSignalAt = lastEnd
      arm(lastEnd)
    }
    void deps.capture().then(done, done)
  }

  function pollTick(): void {
    if (!running) return
    // Skipped while a capture is sweeping: the fingerprint would read the CSSOM the capture
    // is mid-way through reading, and the capture already accounts for everything to date.
    if (!capturing && deps.checkSheets !== null && deps.checkSheets()) signal()
    pollTimer = schedule(pollTick, pollMs)
  }

  return {
    start() {
      if (running) return
      running = true
      teardown = deps.observe(signal)
      if (deps.checkSheets !== null) pollTimer = schedule(pollTick, pollMs)
    },
    stop() {
      if (!running) return
      running = false
      teardown?.()
      teardown = null
      clearFire()
      if (pollTimer !== null) cancel(pollTimer)
      pollTimer = null
      dirty = false
      firstSignalAt = null
    },
    running: () => running,
  }
}
