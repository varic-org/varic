// The board's live update, as decisions: when to poll, and what a poll's answer means.
// A leaf (no react, no service layer) so `test/board_live.test.mjs` runs it alone.
//
// There is no event stream for jobs on either backend, so this is a poll of the list the
// board already reads. It runs ONLY while a ticket is queued or running and the document
// is visible, and never overlaps itself: the next request is armed when the last settles.

export const BOARD_POLL_MS = 4000

interface Row { id: string; status: string }

const ACTIVE = new Set(['queued', 'in_progress'])

export function hasActive(tickets: Row[]): boolean {
  return tickets.some(t => ACTIVE.has(t.status))
}

/** Tickets that were queued or running and no longer are: what is derived from a finished
 *  job (the workstream header, the Changes pane) is read again once for these. */
export function settled(prev: Row[], next: Row[]): string[] {
  const now = new Map(next.map(t => [t.id, t.status]))
  return prev
    .filter(t => ACTIVE.has(t.status) && !ACTIVE.has(now.get(t.id) ?? ''))
    .map(t => t.id)
}

/** The same rows? Then React keeps the array it has and no card re-renders. */
export function sameRows(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

interface Timers {
  set: (fn: () => void, ms: number) => unknown
  clear: (handle: unknown) => void
}

export interface Poller {
  /** `on`: something is active AND the document is visible. `now` asks at once rather than
   *  a full interval later (coming back to a tab that was hidden). */
  set: (on: boolean, now?: boolean) => void
  stop: () => void
}

export function createPoller(
  tick: () => Promise<unknown>,
  ms: number = BOARD_POLL_MS,
  timers: Timers = { set: (fn, t) => setTimeout(fn, t), clear: h => clearTimeout(h as ReturnType<typeof setTimeout>) },
): Poller {
  let on = false
  let busy = false
  let handle: unknown = null

  const arm = (delay: number) => {
    handle = timers.set(() => {
      handle = null
      busy = true
      tick().catch(() => undefined).then(() => {
        busy = false
        if (on) arm(ms)
      })
    }, delay)
  }
  const disarm = () => {
    if (handle !== null) timers.clear(handle)
    handle = null
  }

  return {
    set(next, now = false) {
      on = next
      if (!on) return disarm()
      if (busy) return
      if (handle !== null && !now) return
      disarm()
      arm(now ? 0 : ms)
    },
    stop() {
      on = false
      disarm()
    },
  }
}
