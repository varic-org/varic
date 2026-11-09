import { describe, expect, it } from 'vitest'
import { createDevtoolsControl } from '../devtoolsControl'
import type { CaptureOutcome } from '../../devtools/captureRun'
import type { DevtoolsBridge, StartReport } from '../../devtools/devtoolsBridge'
import type { PacketDraft } from '../../packet/packetDraft'
import type { VerdictKind } from '../../devtools/captureVerdict'

/**
 * The recording's lifecycle around the bridge: the press starts the WATCHER with the
 * baseline, edits become captures with no second press, and discard — Build's path and the
 * panel's Stop — takes the watcher down with the recording. The bridge itself is faked: what
 * it does per capture is devtoolsBridge/captureRun's own test surface.
 */

const REPORT: StartReport = {
  message: 'We read all 2 stylesheets on this page.',
  cost: null,
  unreadable: 0,
  total: 2,
  declaration_count: 1234,
}

function outcomeOf(kind: VerdictKind, changes: number): CaptureOutcome {
  return {
    verdict: { kind, headline: `H-${kind}.`, body: `B-${kind}.`, action: null, caveats: [] },
    entries: [],
    changes: Array.from({ length: changes }, (_, i) => ({ entry_id: `e${i}` })) as never,
    readability: {} as never,
    witness: {} as never,
    reformatted: 0,
    ms: 1,
  }
}

interface Clock {
  now(): number
  schedule(fn: () => void, ms: number): unknown
  cancel(timer: unknown): void
  advance(ms: number): Promise<void>
}

function clock(): Clock {
  let t = 0
  let seq = 0
  const timers = new Map<number, { at: number; fn: () => void }>()
  return {
    now: () => t,
    schedule(fn, ms) {
      const id = ++seq
      timers.set(id, { at: t + ms, fn })
      return id
    },
    cancel(id) {
      timers.delete(id as number)
    },
    async advance(ms) {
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
        for (let i = 0; i < 6; i++) await Promise.resolve()
      }
      t = end
    },
  }
}

function harness(nextOutcome: () => CaptureOutcome) {
  const calls: string[] = []
  const capturedWith: PacketDraft[] = []
  let recording = false
  let captures = 0
  const bridge: DevtoolsBridge = {
    async start() {
      calls.push('start')
      recording = true
      return REPORT
    },
    async capture(draft) {
      calls.push('capture')
      capturedWith.push(draft)
      captures++
      return nextOutcome()
    },
    discard() {
      calls.push('discard')
      recording = false
      captures = 0
    },
    isRecording: () => recording,
    captures: () => captures,
  }
  const toasts: string[] = []
  let announces = 0
  let signalFn: (() => void) | null = null
  let torn = 0
  const budgets: number[] = []
  const time = clock()
  const draft = { build_id: 'bld_1' } as PacketDraft
  const control = createDevtoolsControl({
    bridge,
    markingOn: () => draft,
    announce: () => {
      announces++
    },
    onToast: (message) => toasts.push(message),
    observe: (signal) => {
      signalFn = signal
      return () => {
        torn++
      }
    },
    sheetCheck: (declarations) => {
      budgets.push(declarations)
      return null
    },
    timers: { debounceMs: 1000, cooldownMs: 0, now: time.now, schedule: time.schedule, cancel: time.cancel },
  })
  return {
    control,
    calls,
    capturedWith,
    toasts,
    announces: () => announces,
    signal: () => signalFn?.(),
    watching: () => signalFn !== null,
    teardowns: () => torn,
    budgets,
    time,
    draft,
  }
}

describe('the press is still the opt-in', () => {
  it('nothing watches, nothing captures, until start() — the 2026-08-26 removal stays true', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    expect(h.watching()).toBe(false)
    await h.time.advance(60000)
    expect(h.calls).toEqual([])
  })

  it('start() takes the baseline, says so, and begins watching with the baseline`s own budget', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    const reply = await h.control.start()
    expect(reply).toEqual({ kind: 'started', message: REPORT.message, cost: null, unreadable: 0, total: 2 })
    expect(h.toasts).toEqual([REPORT.message])
    expect(h.watching()).toBe(true)
    // The poll budget is decided from the declaration count the sweep just measured.
    expect(h.budgets).toEqual([1234])
  })

  it('a second start over a held baseline does not stack a second watcher', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    await h.control.start()
    await h.control.start()
    expect(h.budgets).toEqual([1234])
    expect(h.teardowns()).toBe(0)
  })
})

describe('edits capture themselves', () => {
  it('a style signal lands in the change list with no second press', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    await h.control.start()
    h.signal()
    await h.time.advance(1000)
    expect(h.calls).toEqual(['start', 'capture'])
    // Through the SAME funnel every mark uses, and announced so an open panel repaints.
    expect(h.capturedWith).toEqual([h.draft])
    expect(h.announces()).toBe(1)
  })

  it('says what it captured, but never narrates a non-event', async () => {
    let next = outcomeOf('changes', 2)
    const h = harness(() => next)
    await h.control.start()
    h.signal()
    await h.time.advance(1000)
    expect(h.toasts).toContain('H-changes.')

    next = outcomeOf('nothing_changed', 0)
    h.signal()
    await h.time.advance(2000)
    expect(h.toasts).not.toContain('H-nothing_changed.')
  })

  it('a capture that could not see says so WITH its steering — it has no other channel', async () => {
    const h = harness(() => outcomeOf('blind', 0))
    await h.control.start()
    h.signal()
    await h.time.advance(1000)
    expect(h.toasts).toContain('H-blind. B-blind.')
  })

  it('a capture that throws does not take the watcher down', async () => {
    let boom = true
    const h = harness(() => {
      if (boom) throw new Error('baseline gone')
      return outcomeOf('changes', 1)
    })
    await h.control.start()
    h.signal()
    await h.time.advance(1000)
    boom = false
    h.signal()
    await h.time.advance(2000)
    expect(h.calls).toEqual(['start', 'capture', 'capture'])
  })
})

describe('the panel`s explicit capture (the deactivating press`s flush)', () => {
  it('always speaks, even about a non-event — the designer pressed', async () => {
    const h = harness(() => outcomeOf('nothing_changed', 0))
    await h.control.start()
    const reply = await h.control.capture()
    expect(reply.kind).toBe('captured')
    expect(h.toasts).toContain('H-nothing_changed.')
  })
})

describe('discard ends the watcher with the recording', () => {
  it('tears down on discard, whichever path sent it — Build or Stop', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    await h.control.start()
    expect(h.control.discard()).toEqual({ kind: 'discarded' })
    expect(h.calls).toContain('discard')
    expect(h.teardowns()).toBe(1)
  })

  it('a signal after discard captures nothing — no sweep into a dead session', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    await h.control.start()
    h.control.discard()
    h.signal()
    await h.time.advance(10000)
    expect(h.calls.filter((c) => c === 'capture')).toEqual([])
  })

  it('state() answers from the bridge, before and after', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    expect(h.control.state()).toEqual({ kind: 'state', recording: false, captures: 0 })
    await h.control.start()
    expect(h.control.state()).toEqual({ kind: 'state', recording: true, captures: 0 })
    h.control.discard()
    expect(h.control.state()).toEqual({ kind: 'state', recording: false, captures: 0 })
  })
})

/**
 * ONE ACTIVE THING AT A TIME. The PAGE enforces it, because the page is where both states
 * live: contentScript's arm handlers call this before any picker arms, so a stale panel — or
 * one that never learned a picker was armed — can still never arm over a live recording.
 */
describe('stopIfRecording — the arm-path guard', () => {
  it('flushes one final capture, then discards, and reports the stop', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    await h.control.start()
    expect(await h.control.stopIfRecording()).toBe(true)
    // The flush FIRST: an edit still inside the debounce window rides the arm instead of
    // dying with the recording (R5) — then the same teardown every discard takes.
    expect(h.calls).toEqual(['start', 'capture', 'discard'])
    expect(h.teardowns()).toBe(1)
  })

  it('is a no-op over no recording — answers false and touches nothing', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    expect(await h.control.stopIfRecording()).toBe(false)
    expect(h.calls).toEqual([])
  })

  it('a flush that throws is still a stop — the discard lands regardless', async () => {
    const h = harness(() => {
      throw new Error('baseline gone')
    })
    await h.control.start()
    expect(await h.control.stopIfRecording()).toBe(true)
    expect(h.calls).toEqual(['start', 'capture', 'discard'])
  })

  it('after it, an edit signal captures nothing — the watcher died with the recording', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    await h.control.start()
    await h.control.stopIfRecording()
    h.signal()
    await h.time.advance(10000)
    expect(h.calls.filter((c) => c === 'capture')).toEqual(['capture'])
  })
})

describe('state answers from the bridge', () => {
  it('before and after a stopIfRecording', async () => {
    const h = harness(() => outcomeOf('changes', 1))
    expect(h.control.state()).toEqual({ kind: 'state', recording: false, captures: 0 })
    await h.control.start()
    expect(h.control.state()).toEqual({ kind: 'state', recording: true, captures: 0 })
    await h.control.stopIfRecording()
    expect(h.control.state()).toEqual({ kind: 'state', recording: false, captures: 0 })
  })
})
