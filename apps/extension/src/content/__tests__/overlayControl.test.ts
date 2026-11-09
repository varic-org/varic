import { describe, expect, it } from 'vitest'
import { createOverlayControl } from '../overlayControl'
import type { CaptureController } from '../../overlay/captureController'

/**
 * The picker's lifecycle, driven for real — this is the seam contentScript.ts cannot offer
 * (its chrome listeners fire at import). Two rules live here:
 *
 * ONE ACTIVE THING AT A TIME: no arm lands until any live recording is over. The stop
 * itself — flush first, then discard — is pinned in devtoolsControl.test.ts; what this
 * file pins is that the arm path actually waits for it.
 *
 * AND THE OVERLAY IS BUILT ONLY FOR MARKING: first arm creates it, a disarm never does —
 * the panel sends overlay-mode:null on every screen switch, mostly at pages that were
 * never armed, and each would otherwise grow a shadow root and a dock into a page whose
 * performance profile we were never invited into.
 */
function harness() {
  const calls: string[] = []
  let built = 0
  const controller: CaptureController = {
    arm: (mode) => calls.push(`arm:${mode ?? 'pick'}`),
    disarm: () => calls.push('disarm'),
    destroy: () => calls.push('destroy'),
    isArmed: () => false,
    armedMode: () => null,
  }
  const control = createOverlayControl({
    controller: () => {
      built++
      return controller
    },
    stopRecording: async () => {
      calls.push('stop-recording')
      return false
    },
  })
  return { control, calls, built: () => built }
}

describe('one active thing at a time', () => {
  it('every arm waits for the recording stop before the mode lands', async () => {
    const h = harness()
    await h.control.arm('region')
    // The order IS the invariant: stop first, arm after — never a picker over a recording.
    expect(h.calls).toEqual(['stop-recording', 'arm:region'])
  })

  it('an arm with no mode still stops first, then arms pick', async () => {
    const h = harness()
    await h.control.arm()
    expect(h.calls).toEqual(['stop-recording', 'arm:pick'])
  })

  it('the arm truly waits — a slow stop finishes before the controller exists', async () => {
    const events: string[] = []
    let release: () => void = () => undefined
    const control = createOverlayControl({
      controller: () => {
        events.push('built')
        return { arm: () => events.push('armed') } as unknown as CaptureController
      },
      stopRecording: () =>
        new Promise((resolve) => {
          release = () => {
            events.push('stopped')
            resolve(true)
          }
        }),
    })
    const armed = control.arm('region')
    expect(events).toEqual([])
    release()
    await armed
    expect(events).toEqual(['stopped', 'built', 'armed'])
  })
})

describe('a mode this build cannot arm', () => {
  /**
   * Draw was removed on 2026-10-13 and Measure merged into Pick the same day (a Shift-click
   * measures). The arm arrives as a message: a sender older than this page can still ask
   * for either. The answer is nothing at all — not a throw, and not the half-measures
   * either, because an arm that will never land must not end a live recording or build a
   * shadow root into the page on its way to doing nothing.
   */
  const STALE = ['draw', 'measure'] as never[]

  it.each(STALE)('%s is ignored — nothing arms, no recording is stopped, no overlay is built', async (stale) => {
    const h = harness()
    await expect(h.control.arm(stale)).resolves.toBeUndefined()
    expect(h.calls).toEqual([])
    expect(h.built()).toBe(0)
  })

  it.each(STALE)('%s leaves the mode that was armed before it exactly as it was', async (stale) => {
    const h = harness()
    await h.control.arm('region')
    await h.control.arm(stale)
    expect(h.calls).toEqual(['stop-recording', 'arm:region'])
  })
})

describe('the overlay exists only for marking', () => {
  it('a disarm never grows an overlay just to tear it down', async () => {
    const h = harness()
    h.control.disarm()
    h.control.disarm()
    expect(h.built()).toBe(0)
    expect(h.calls).toEqual([])
  })

  it('is built once, on the first arm, and reused after', async () => {
    const h = harness()
    await h.control.arm('pick')
    await h.control.arm('region')
    h.control.disarm()
    expect(h.built()).toBe(1)
    expect(h.calls).toEqual(['stop-recording', 'arm:pick', 'stop-recording', 'arm:region', 'disarm'])
  })

  it('close destroys and the next arm rebuilds from scratch', async () => {
    const h = harness()
    await h.control.arm('pick')
    h.control.close()
    // A destroyed controller holds a detached shadow root; handing it the next arm is the
    // bug the rebuild exists to prevent.
    await h.control.arm('pick')
    expect(h.built()).toBe(2)
    expect(h.calls).toContain('destroy')
  })

  it('close with nothing built destroys nothing', () => {
    const h = harness()
    h.control.close()
    expect(h.calls).toEqual([])
  })
})
