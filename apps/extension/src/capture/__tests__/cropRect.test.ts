import { MAX_CROP_EDGE, bitmapScale, fitWithin, toDeviceRect } from '../cropRect'
import { describe, expect, it } from 'vitest'

/**
 * THE CLASSIC BUG, pinned. The overlay's rects are CSS pixels; `captureVisibleTab` returns
 * device pixels. Crop with the CSS rect on a 2× display and you get the top-left quarter of
 * what the designer drew a box around — and it looks like a plausible crop, which is why it
 * ships. Every assertion below is one of the ways that goes wrong.
 */
describe('placing a CSS rect on a device-pixel bitmap', () => {
  it('scales by the ratio the bitmap actually has, not by an assumed dpr', () => {
    // 1440 CSS wide, 2880 bitmap: everything doubles.
    const scale = bitmapScale({ w: 1440, h: 900 }, { w: 2880, h: 1800 }, 2)
    expect(scale).toBe(2)
    expect(toDeviceRect({ x: 100, y: 50, w: 200, h: 80 }, scale, { w: 2880, h: 1800 })).toEqual({
      x: 200,
      y: 100,
      w: 400,
      h: 160,
    })
  })

  it('believes the bitmap over devicePixelRatio when the two disagree', () => {
    // Chrome caps very large captures, so dpr says 3 and the bitmap says 2. Trusting dpr here
    // crops a third of the way off the right edge of everything.
    expect(bitmapScale({ w: 1000, h: 800 }, { w: 2000, h: 1600 }, 3)).toBe(2)
  })

  it('falls back to dpr only when the viewport width is unknown', () => {
    expect(bitmapScale({ w: 0, h: 0 }, { w: 100, h: 100 }, 2)).toBe(2)
    expect(bitmapScale({ w: 0, h: 0 }, { w: 100, h: 100 }, 0)).toBe(1)
  })

  it('rounds outward, so a 1px hairline survives the crop that was taken of it', () => {
    const rect = { x: 10.4, y: 10.4, w: 1.2, h: 1.2 }
    expect(toDeviceRect(rect, 1, { w: 100, h: 100 })).toEqual({ x: 10, y: 10, w: 2, h: 2 })
  })

  it('clamps a rect that runs off the right and bottom edges', () => {
    const rect = { x: 900, y: 700, w: 400, h: 400 }
    expect(toDeviceRect(rect, 1, { w: 1000, h: 800 })).toEqual({ x: 900, y: 700, w: 100, h: 100 })
  })

  it('clamps a rect that starts above and left of the viewport', () => {
    const rect = { x: -50, y: -20, w: 100, h: 100 }
    expect(toDeviceRect(rect, 1, { w: 1000, h: 800 })).toEqual({ x: 0, y: 0, w: 50, h: 80 })
  })

  it('returns null — not a 0×0 image — for a rect entirely off the bitmap', () => {
    expect(toDeviceRect({ x: 2000, y: 0, w: 10, h: 10 }, 1, { w: 1000, h: 800 })).toBeNull()
    expect(toDeviceRect({ x: 0, y: 0, w: 0, h: 10 }, 1, { w: 1000, h: 800 })).toBeNull()
  })

  it('clamps at the edge AFTER scaling, not before', () => {
    // 700 CSS px into a 1000 CSS px viewport is 1400 into a 2000px bitmap; a clamp applied to
    // the CSS rect first would leave 300 CSS px and then double it to 600, off the end.
    expect(toDeviceRect({ x: 700, y: 0, w: 400, h: 10 }, 2, { w: 2000, h: 1600 })).toEqual({
      x: 1400,
      y: 0,
      w: 600,
      h: 20,
    })
  })
})

describe('bounding what gets encoded', () => {
  it('leaves anything already within the cap alone', () => {
    expect(fitWithin({ w: 800, h: 600 })).toEqual({ w: 800, h: 600, scale: 1 })
  })

  it('caps the LONGEST edge and keeps the aspect ratio', () => {
    const fitted = fitWithin({ w: 3200, h: 1600 })
    expect(fitted.w).toBe(MAX_CROP_EDGE)
    expect(fitted.h).toBe(800)
    expect(fitted.scale).toBe(0.5)
  })

  it('caps a tall crop by its height', () => {
    expect(fitWithin({ w: 800, h: 3200 })).toEqual({ w: 400, h: 1600, scale: 0.5 })
  })

  it('never rounds a thin strip away to a zero-height canvas', () => {
    const fitted = fitWithin({ w: 4000, h: 2 })
    expect(fitted.w).toBe(MAX_CROP_EDGE)
    expect(fitted.h).toBe(1)
  })

  it('never upscales', () => {
    expect(fitWithin({ w: 10, h: 10 }).scale).toBe(1)
    expect(fitWithin({ w: 0, h: 0 })).toEqual({ w: 0, h: 0, scale: 1 })
  })

  it('bounds the encoded pixel count regardless of how big the source was', () => {
    for (const source of [
      { w: 5760, h: 3600 },
      { w: 12000, h: 40 },
      { w: 40, h: 12000 },
    ]) {
      const fitted = fitWithin(source)
      expect(Math.max(fitted.w, fitted.h)).toBeLessThanOrEqual(MAX_CROP_EDGE)
    }
  })
})
