import { describe, expect, it } from 'vitest'
import { PICK_CONTEXT_PADDING, contextRect, createPickCrop, ringRect } from '../pickCrop'
import type { Box } from '../elementWalk'
import type { ImageEvidence } from '../bitmapSource'

/**
 * The race these tests pin is Draw mode's generation-counter bug (the mode was removed on
 * 2026-10-13; the guard outlived it here), ported forward before it
 * could be re-made: the crop is a full round trip and the designer is faster than it. A
 * stale crop attaching to the WRONG pick would be element A's screenshot riding element B's
 * mark — worse than no picture, because it reads as evidence.
 */

function box(left: number, top: number, width: number, height: number): Box {
  return { left, top, width, height, right: left + width, bottom: top + height }
}

const VIEWPORT = { w: 1440, h: 900 }

describe('contextRect', () => {
  it('pads the element box on every side', () => {
    const rect = contextRect(box(400, 300, 200, 100), VIEWPORT)
    expect(rect).toEqual({
      x: 400 - PICK_CONTEXT_PADDING,
      y: 300 - PICK_CONTEXT_PADDING,
      w: 200 + 2 * PICK_CONTEXT_PADDING,
      h: 100 + 2 * PICK_CONTEXT_PADDING,
    })
  })

  it('clamps to the viewport — captureVisibleTab photographs nothing outside it', () => {
    const rect = contextRect(box(10, 10, 1500, 100), VIEWPORT)
    expect(rect.x).toBe(0)
    expect(rect.y).toBe(0)
    expect(rect.x + rect.w).toBe(VIEWPORT.w)
  })

  it('never goes negative for an element entirely off screen', () => {
    const rect = contextRect(box(-500, -500, 100, 100), VIEWPORT)
    expect(rect.w).toBe(0)
    expect(rect.h).toBe(0)
  })
})

describe('ringRect', () => {
  it('is the element box itself, in CSS px', () => {
    expect(ringRect(box(40, 60, 300, 120))).toEqual({ x: 40, y: 60, w: 300, h: 120 })
  })
})

describe('createPickCrop — the generation counter', () => {
  const evidence = (id: string): ImageEvidence => ({ available: true, asset_id: id })

  function deferred() {
    let resolve!: (image: ImageEvidence) => void
    let reject!: (err: unknown) => void
    const promise = new Promise<ImageEvidence>((res, rej) => {
      resolve = res
      reject = rej
    })
    return { promise, resolve, reject }
  }

  const flush = () => new Promise<void>((res) => setTimeout(res, 0))

  it('holds the crop once it lands', async () => {
    const crop = createPickCrop()
    const take = deferred()
    crop.start(() => take.promise)
    expect(crop.taken()).toBeUndefined()
    take.resolve(evidence('as_1'))
    await flush()
    expect(crop.taken()).toEqual(evidence('as_1'))
  })

  it('a submit before the crop lands simply carries no crop — the mark never waits', () => {
    const crop = createPickCrop()
    crop.start(() => deferred().promise)
    // What pickMode reads at submit time. In flight is undefined, not a promise to await.
    expect(crop.taken()).toBeUndefined()
  })

  it('DROPS a stale crop — a re-pick supersedes whatever is still in flight', async () => {
    const crop = createPickCrop()
    const first = deferred()
    const second = deferred()
    crop.start(() => first.promise)
    crop.start(() => second.promise)
    // The first pick's crop resolves AFTER the second pick was made. It must not attach.
    first.resolve(evidence('as_stale'))
    await flush()
    expect(crop.taken()).toBeUndefined()
    second.resolve(evidence('as_current'))
    await flush()
    expect(crop.taken()).toEqual(evidence('as_current'))
  })

  /**
   * THE QUEUE IS TOLD, not only the holder. A superseded crop that is still waiting its turn
   * must never be photographed: twenty re-picks in a second were twenty-one screenshots.
   */
  it('tells the shot queue when a crop stops being wanted — on a re-pick and on a reset', () => {
    const crop = createPickCrop()
    const wanted: Array<() => boolean> = []
    const take = (w: () => boolean): Promise<never> => {
      wanted.push(w)
      return new Promise<never>(() => undefined)
    }
    crop.start(take)
    expect(wanted[0]()).toBe(true)
    crop.start(take)
    expect(wanted[0]()).toBe(false)
    expect(wanted[1]()).toBe(true)
    crop.reset()
    expect(wanted[1]()).toBe(false)
  })

  it('reset drops both the held crop and anything in flight', async () => {
    const crop = createPickCrop()
    const take = deferred()
    crop.start(() => take.promise)
    crop.reset()
    take.resolve(evidence('as_late'))
    await flush()
    expect(crop.taken()).toBeUndefined()
  })

  it('a rejection is a missing crop, never an unhandled error that loses the pick', async () => {
    const crop = createPickCrop()
    const take = deferred()
    crop.start(() => take.promise)
    take.reject(new Error('worker torn down'))
    await flush()
    expect(crop.taken()).toBeUndefined()
  })
})
