import { describe, expect, it } from 'vitest'
import { createAutoCapture } from '../autoCapture'
import type { AutoCaptureDeps } from '../autoCapture'

/**
 * WHEN the recording sweeps, tested on a hand clock. The scheduler is the whole feature:
 * capture itself is `runCapture`, tested where it lives, and superseding is the draft's
 * (`packetDraft.test.ts` pins "replaces, never stacks"). What is pinned here is that the
 * sweep — a 100-780ms main-thread freeze on somebody else's page — runs exactly when the
 * design says: after an edit settles, never in a storm, never after stop.
 */

interface Harness {
  auto: ReturnType<typeof createAutoCapture>
  captures: number[]
  signal(): void
  advance(ms: number): Promise<void>
  teardowns(): number
  time(): number
  /** Timers currently armed — how a test proves nothing recurring was ever scheduled. */
  pending(): number
}

function harness(overrides: Partial<AutoCaptureDeps> = {}): Harness {
  let t = 0
  let seq = 0
  const timers = new Map<number, { at: number; fn: () => void }>()
  const captures: number[] = []
  let signalFn: (() => void) | null = null
  let torn = 0
  const auto = createAutoCapture({
    capture: async () => {
      captures.push(t)
    },
    observe: (signal) => {
      signalFn = signal
      return () => {
        torn++
      }
    },
    checkSheets: null,
    debounceMs: 1000,
    maxWaitMs: 4000,
    cooldownMs: 4000,
    pollMs: 2000,
    now: () => t,
    schedule: (fn, ms) => {
      const id = ++seq
      timers.set(id, { at: t + ms, fn })
      return id
    },
    cancel: (id) => {
      timers.delete(id as number)
    },
    ...overrides,
  })
  async function advance(ms: number): Promise<void> {
    const end = t + ms
    for (;;) {
      let nextId: number | null = null
      for (const [id, timer] of timers) {
        const best = (nextId === null ? undefined : timers.get(nextId)) ?? null
        if (timer.at <= end && (best === null || timer.at < best.at)) nextId = id
      }
      if (nextId === null) break
      const timer = timers.get(nextId)
      timers.delete(nextId)
      if (timer === undefined) break
      t = timer.at
      timer.fn()
      // Let the capture promise and its completion callback settle.
      for (let i = 0; i < 4; i++) await Promise.resolve()
    }
    t = end
  }
  return {
    auto,
    captures,
    signal: () => signalFn?.(),
    advance,
    teardowns: () => torn,
    time: () => t,
    pending: () => timers.size,
  }
}

describe('a change is captured without a second press', () => {
  it('sweeps about a second after the LAST change, not the first', async () => {
    const h = harness()
    h.auto.start()
    h.signal()
    await h.advance(500)
    h.signal()
    await h.advance(2000)
    expect(h.captures).toEqual([1500])
  })

  it('a burst of edits costs ONE sweep — the whole point of the debounce', async () => {
    const h = harness()
    h.auto.start()
    for (let i = 0; i < 5; i++) {
      h.signal()
      await h.advance(100)
    }
    await h.advance(3000)
    expect(h.captures).toHaveLength(1)
  })

  it('a later settled edit sweeps AGAIN — each capture replaces the last upstream (§6.4)', async () => {
    const h = harness()
    h.auto.start()
    h.signal()
    await h.advance(1000) // capture 1 at t=1000
    await h.advance(4000) // past the cooldown
    h.signal()
    await h.advance(2000)
    expect(h.captures).toHaveLength(2)
  })
})

describe('no change means no sweep', () => {
  it('never captures on its own clock — only a signal starts one', async () => {
    const h = harness()
    h.auto.start()
    await h.advance(60000)
    expect(h.captures).toEqual([])
  })
})

describe('the page must not jank', () => {
  it('the cooldown floors the gap between two sweeps, whatever the edits do', async () => {
    const h = harness()
    h.auto.start()
    h.signal()
    await h.advance(1000) // capture 1 at t=1000
    h.signal() // t=2000 after this advance? no — signal lands at t=1000
    await h.advance(6000)
    expect(h.captures).toEqual([1000, 5000]) // 5000 = 1000 + cooldown 4000
  })

  it('maxWait stops a page that never stops moving from starving a real edit', async () => {
    // A page whose own scripts write inline styles every 500ms resets the debounce forever;
    // the first signal starts a clock that fires regardless.
    const h = harness()
    h.auto.start()
    for (let i = 0; i < 8; i++) {
      h.signal()
      await h.advance(500)
    }
    expect(h.captures).toEqual([4000])
  })
})

describe('the rule-edit poll', () => {
  it('captures a sheet change the DOM never announces', async () => {
    let moved = false
    const h = harness({ checkSheets: () => moved })
    h.auto.start()
    await h.advance(3000)
    expect(h.captures).toEqual([])
    moved = true
    await h.advance(2000) // poll at 4000 says yes
    moved = false
    await h.advance(2000) // debounce fires 1000 after the signal
    expect(h.captures).toEqual([5000])
  })

  it('does not poll at all on a page over the declaration budget (checkSheets null)', async () => {
    // §6.6: a periodic sweep on a heavy page is "fatal for anything polling". With the check
    // refused, nothing recurring is ever scheduled — a long idle schedules and captures nothing.
    const h = harness({ checkSheets: null })
    h.auto.start()
    await h.advance(60000)
    expect(h.captures).toEqual([])
    expect(h.pending()).toBe(0)
  })
})

describe('an edit made DURING a sweep is not dropped', () => {
  it('re-arms when the sweep finishes, behind the cooldown', async () => {
    let sweeps = 0
    const releases: Array<() => void> = []
    const h = harness({
      capture: () => {
        sweeps++
        return new Promise<void>((resolve) => {
          releases.push(resolve)
        })
      },
    })
    h.auto.start()
    h.signal()
    await h.advance(1000) // sweep 1 starts and hangs
    h.signal() // a real edit mid-sweep — our own overlay mutations are filtered upstream
    releases.shift()?.()
    for (let i = 0; i < 4; i++) await Promise.resolve()
    // Re-armed off the sweep's END, floored by the cooldown: not a moment before 5000.
    await h.advance(3999)
    expect(sweeps).toBe(1)
    await h.advance(1)
    expect(sweeps).toBe(2)
  })
})

describe('stop ends observation', () => {
  it('tears the observer down and cancels a pending sweep', async () => {
    const h = harness()
    h.auto.start()
    h.signal()
    h.auto.stop()
    expect(h.teardowns()).toBe(1)
    await h.advance(10000)
    expect(h.captures).toEqual([])
  })

  it('ignores a signal that arrives after stop', async () => {
    const h = harness()
    h.auto.start()
    h.auto.stop()
    h.signal()
    await h.advance(10000)
    expect(h.captures).toEqual([])
  })

  it('stops the poll with the observer', async () => {
    let asked = 0
    const h = harness({
      checkSheets: () => {
        asked++
        return false
      },
    })
    h.auto.start()
    await h.advance(4000)
    const before = asked
    h.auto.stop()
    await h.advance(10000)
    expect(asked).toBe(before)
  })
})
