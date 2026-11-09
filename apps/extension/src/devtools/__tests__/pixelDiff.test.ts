import { CHANGED_FRACTION, CHANNEL_DELTA, MIN_CHANGED_SAMPLES, comparePixels } from '../pixelDiff'
import { describe, expect, it } from 'vitest'
import { paint, shot, wobble } from '../pixelFixture'

/**
 * The two fixtures that matter are the caret and the recolour, and they have to come out
 * differently. A threshold that catches both is noise; one that catches neither is the silent
 * miss this instrument was built to close.
 */
describe('what counts as the page having changed', () => {
  it('sees a repaint-only change — the exact thing geometry is blind to', () => {
    const before = shot()
    // A 44 × 5 sample block ≈ a 200 × 22 CSS px run of text, recoloured #FAFAFA -> #333.
    const after = paint(before, { x: 40, y: 60, w: 44, h: 5 }, [51, 51, 51])
    const result = comparePixels(before, after)
    expect(result.comparable).toBe(true)
    expect(result.moved).toBe(true)
    expect(result.changed).toBe(220)
  })

  it('does not fire on a blinking text caret', () => {
    const before = shot()
    // A 2 × 16 CSS px caret is under half a sample wide; 1 × 4 samples is already generous.
    const after = paint(before, { x: 100, y: 100, w: 1, h: 4 }, [0, 0, 0])
    const result = comparePixels(before, after)
    expect(result.changed).toBe(4)
    expect(result.changed).toBeLessThan(MIN_CHANGED_SAMPLES)
    expect(result.moved).toBe(false)
  })

  it('does not fire on antialiasing wobble across the whole frame', () => {
    const before = shot()
    const after = wobble(before, CHANNEL_DELTA - 1)
    // Every single sample differs, and none differs ENOUGH. Both facts are load-bearing.
    expect(comparePixels(before, after).changed).toBe(0)
    expect(comparePixels(before, after).moved).toBe(false)
  })

  it('a wobble one step past the threshold is a change — the bar is where it says it is', () => {
    const before = shot()
    const after = wobble(before, CHANNEL_DELTA + 1)
    expect(comparePixels(before, after).moved).toBe(true)
  })

  it('holds the fraction floor: 31 samples is under it, 33 is over', () => {
    const before = shot()
    const floor = Math.ceil(320 * 200 * CHANGED_FRACTION)
    expect(floor).toBe(32)
    const under = paint(before, { x: 0, y: 0, w: 31, h: 1 }, [0, 0, 0])
    const over = paint(before, { x: 0, y: 0, w: 33, h: 1 }, [0, 0, 0])
    expect(comparePixels(before, under).moved).toBe(false)
    expect(comparePixels(before, over).moved).toBe(true)
  })

  it('sees a hue swap that a luma comparison would score as zero', () => {
    const before = shot({ base: [255, 0, 0] })
    // Equal-luminance-ish red -> teal. A grayscale diff misses this entirely.
    const after = paint(before, { x: 0, y: 0, w: 60, h: 10 }, [0, 128, 128])
    expect(comparePixels(before, after).moved).toBe(true)
  })
})

describe('when the two shots cannot be held against each other', () => {
  it('refuses a scrolled pair rather than reporting the whole viewport as changed', () => {
    const before = shot({ scroll: { x: 0, y: 0 } })
    const after = shot({ scroll: { x: 0, y: 400 } })
    const result = comparePixels(before, after)
    expect(result.comparable).toBe(false)
    expect(result.moved).toBe(false)
    expect(result.reason).toContain('scrolled')
  })

  it('refuses a resized pair', () => {
    const result = comparePixels(shot(), shot({ w: 300 }))
    expect(result.comparable).toBe(false)
    expect(result.reason).toContain('resized')
  })

  it('refuses a missing shot, and says which fact that is', () => {
    expect(comparePixels(null, shot()).reason).toBe('no screenshot was taken')
    expect(comparePixels(shot(), null).comparable).toBe(false)
  })

  it('an empty frame is not a comparison of zero differences', () => {
    const empty = { w: 0, h: 0, rgb: new Uint8ClampedArray(0), scroll: { x: 0, y: 0 } }
    expect(comparePixels(empty, empty).comparable).toBe(false)
  })
})
