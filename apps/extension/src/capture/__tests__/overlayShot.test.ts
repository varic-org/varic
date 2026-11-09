import { describe, expect, it } from 'vitest'
import { SHOT_ATTRIBUTE, createOverlayShot } from '../overlayShot'
import { SHOT_TIMED_OUT, settledShot } from '../tabBitmap'
import { createShotQueue } from '../shotQueue'
import type { ViewportShot } from '../../types/messages'

/**
 * ONE SHOT FOR EVERYTHING — pick and region crops, the lens, and the DevTools witness.
 *
 * The witness used to have a hide of its own (an inline `display` on the host) that the
 * overlay's own stylesheet overrode, so it hid nothing: every baseline and every after-frame
 * of a DevTools recording carried our "Reading what changed…" toast, and the pixel verdict
 * was comparing our chrome with our chrome. These are the rules of the path it shares now.
 */
const good: ViewportShot = { ok: true, data_url: 'data:image/png;base64,AA==', taken_at: 1 }

function rig(over: { painted?: () => boolean; capture?: () => Promise<ViewportShot>; noHost?: boolean } = {}) {
  const log: string[] = []
  let now = 0
  const host = {
    setAttribute: (name: string) => void log.push(`raise:${name}`),
    removeAttribute: (name: string) => void log.push(`lower:${name}`),
  }
  const queue = createShotQueue({ now: () => now, wait: async (ms) => void (now += ms) })
  const shot = createOverlayShot({
    queue,
    host: () => (over.noHost === true ? null : host),
    painted: over.painted ?? (() => true),
    frame: async () => void log.push('frame'),
    capture:
      over.capture ??
      (async () => {
        log.push('capture')
        return good
      }),
  })
  return { shot, log, queue }
}

describe('a shot with our overlay on screen', () => {
  it('raises the curtain, waits TWO frames for it to paint, captures, and lowers it', async () => {
    const r = rig()
    expect(await r.shot()).toBe(good)
    expect(r.log).toEqual([`raise:${SHOT_ATTRIBUTE}`, 'frame', 'frame', 'capture', `lower:${SHOT_ATTRIBUTE}`])
  })

  it('lowers the curtain when the shot is refused', async () => {
    const r = rig({ capture: async () => ({ ok: false, error: 'activeTab has lapsed for this tab' }) })
    expect(await r.shot()).toEqual({ ok: false, error: 'activeTab has lapsed for this tab' })
    expect(r.log.at(-1)).toBe(`lower:${SHOT_ATTRIBUTE}`)
  })

  it('lowers the curtain when the worker never answers — the shot times out, the page is not stranded', async () => {
    const timers: Array<() => void> = []
    const r = rig({
      capture: () => settledShot(new Promise<ViewportShot>(() => undefined), () => new Promise<void>((fire) => timers.push(fire))),
    })
    const pending = r.shot()
    for (let i = 0; i < 6; i++) await Promise.resolve()
    expect(r.log.at(-1)).toBe('frame')
    timers.forEach((fire) => fire())
    expect(await pending).toEqual({ ok: false, error: SHOT_TIMED_OUT })
    expect(r.log.at(-1)).toBe(`lower:${SHOT_ATTRIBUTE}`)
  })

  it('lowers the curtain even when the capture throws', async () => {
    const r = rig({
      capture: async () => {
        throw new Error('Extension context invalidated')
      },
    })
    await expect(r.shot()).rejects.toThrow('Extension context invalidated')
    expect(r.log.at(-1)).toBe(`lower:${SHOT_ATTRIBUTE}`)
  })
})

/**
 * A DevTools recording usually has NOTHING of ours on screen: no picker is armed, and the
 * last toast has gone. An auto-capture fires about a second after every edit — raising a
 * curtain over nothing would be a wait, and on a page with a toast up, a blink, per edit.
 */
describe('a shot with nothing of ours on screen', () => {
  it('does not raise the curtain and waits for no frame', async () => {
    const r = rig({ painted: () => false })
    expect(await r.shot()).toBe(good)
    expect(r.log).toEqual(['capture'])
  })

  it('asks at the shot`s turn, not when it was queued', async () => {
    let onScreen = false
    const r = rig({ painted: () => onScreen })
    const queued = r.shot()
    // A toast goes up after the shot was asked for but before it is taken: it must be hidden.
    onScreen = true
    await queued
    expect(r.log.filter((line) => line.startsWith('raise'))).toHaveLength(1)
  })

  it('is taken all the same before the overlay has ever been built', async () => {
    const r = rig({ noHost: true })
    expect(await r.shot()).toBe(good)
    expect(r.log).toEqual(['capture'])
  })
})

describe('what may be dropped, and what may not', () => {
  it('a witness shot passes no condition and is ALWAYS taken — the flush on deactivate is one', async () => {
    const r = rig()
    let lensWanted = true
    const lens = r.shot(() => lensWanted)
    const crop = r.shot(() => false)
    const flush = r.shot()
    lensWanted = false
    expect(await lens).toBeNull()
    expect(await crop).toBeNull()
    expect(await flush).toBe(good)
    expect(r.log.filter((line) => line === 'capture')).toHaveLength(1)
  })

  it('a dropped shot never touches the curtain', async () => {
    const r = rig()
    expect(await r.shot(() => false)).toBeNull()
    expect(r.log).toEqual([])
  })

  it('a picker shot and a witness shot asked for together are both taken, one after the other', async () => {
    const r = rig()
    const [crop, witness] = await Promise.all([r.shot(() => true), r.shot()])
    expect([crop, witness]).toEqual([good, good])
    const raises = r.log.map((line, i) => (line.startsWith('raise') ? i : -1)).filter((i) => i >= 0)
    const lowers = r.log.map((line, i) => (line.startsWith('lower') ? i : -1)).filter((i) => i >= 0)
    expect(raises).toHaveLength(2)
    expect(lowers[0]).toBeLessThan(raises[1])
  })
})
