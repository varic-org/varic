import { LENS_CLEARANCE, LENS_DIAMETER, LENS_ZOOM, lensPlacement, lensView, outlineInLens, pointInLens } from '../loupeGeometry'
import { describe, expect, it } from 'vitest'

const VIEWPORT = { w: 1440, h: 900 }
const RETINA = { w: 2880, h: 1800 }

/**
 * The lens appears while Z is held, BESIDE the pointer. The loupe it replaced sat on top of
 * the cursor and hid it; the rule this file pins is that the lens can never do that.
 */
describe('where the lens sits', () => {
  const contains = (at: { left: number; top: number }, p: { x: number; y: number }): boolean =>
    p.x >= at.left && p.x <= at.left + LENS_DIAMETER && p.y >= at.top && p.y <= at.top + LENS_DIAMETER

  it('is up and to the right of the pointer, 22px clear', () => {
    expect(lensPlacement({ x: 700, y: 400 }, VIEWPORT)).toEqual({ left: 722, top: 400 - 132 - 22 })
    expect(LENS_CLEARANCE).toBe(22)
  })

  it('flips to the left of the pointer at the right edge', () => {
    expect(lensPlacement({ x: 1400, y: 400 }, VIEWPORT).left).toBe(1400 - 22 - 132)
  })

  it('flips below the pointer at the top edge', () => {
    expect(lensPlacement({ x: 700, y: 60 }, VIEWPORT).top).toBe(60 + 22)
  })

  it('flips both ways in the top-right corner, and stays on screen', () => {
    const at = lensPlacement({ x: 1430, y: 10 }, VIEWPORT)
    expect(at).toEqual({ left: 1430 - 22 - 132, top: 32 })
    expect(at.left + LENS_DIAMETER).toBeLessThanOrEqual(VIEWPORT.w)
  })

  it('is fully on screen in every corner and along every edge', () => {
    for (const point of [
      { x: 0, y: 0 },
      { x: 1440, y: 0 },
      { x: 0, y: 900 },
      { x: 1440, y: 900 },
      { x: 720, y: 0 },
      { x: 720, y: 900 },
      { x: 0, y: 450 },
      { x: 1440, y: 450 },
    ]) {
      const at = lensPlacement(point, VIEWPORT)
      const where = `pointer at ${point.x},${point.y}`
      expect(at.left, where).toBeGreaterThanOrEqual(0)
      expect(at.top, where).toBeGreaterThanOrEqual(0)
      expect(at.left + LENS_DIAMETER, where).toBeLessThanOrEqual(VIEWPORT.w)
      expect(at.top + LENS_DIAMETER, where).toBeLessThanOrEqual(VIEWPORT.h)
    }
  })

  it('never covers the pointer, anywhere in the viewport', () => {
    for (let x = 0; x <= VIEWPORT.w; x += 16) {
      for (let y = 0; y <= VIEWPORT.h; y += 12) {
        const at = lensPlacement({ x, y }, VIEWPORT)
        expect(contains(at, { x, y }), `pointer at ${x},${y}`).toBe(false)
      }
    }
  })
})

describe('which patch of the frame it magnifies', () => {
  it('takes a patch exactly diameter/zoom CSS px across — 33px at 4×', () => {
    const view = lensView({ x: 700, y: 400 }, VIEWPORT, RETINA, 2)
    expect(LENS_DIAMETER / LENS_ZOOM).toBe(33)
    expect(view?.source.w).toBe(66)
    expect(view?.source.h).toBe(66)
    expect(view?.sourceCss.w).toBe(33)
  })

  it('centres the patch on the pointer', () => {
    const view = lensView({ x: 700, y: 400 }, VIEWPORT, RETINA, 2)
    expect(Math.abs((view?.sourceCss.x ?? 0) - (700 - 16.5))).toBeLessThanOrEqual(0.5)
    expect(Math.abs((view?.sourceCss.y ?? 0) - (400 - 16.5))).toBeLessThanOrEqual(0.5)
  })

  it('reads the same page point on a 1x display — the magnification is not dpr-dependent', () => {
    const retina = lensView({ x: 700, y: 400 }, VIEWPORT, RETINA, 2)
    const plain = lensView({ x: 700, y: 400 }, VIEWPORT, { w: 1440, h: 900 }, 1)
    expect(Math.abs(retina!.source.x / 2 - plain!.source.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(retina!.source.y / 2 - plain!.source.y)).toBeLessThanOrEqual(1)
    expect(Math.abs(retina!.sourceCss.w - plain!.sourceCss.w)).toBeLessThanOrEqual(0.5)
    expect([retina!.left, retina!.top]).toEqual([plain!.left, plain!.top])
  })

  it('SHIFTS the patch inward at a page edge instead of shrinking it', () => {
    // Shrinking would silently change the zoom factor.
    const near = lensView({ x: 2, y: 2 }, VIEWPORT, RETINA, 2)
    expect(near?.source).toEqual({ x: 0, y: 0, w: 66, h: 66 })
    const far = lensView({ x: 1439, y: 899 }, VIEWPORT, RETINA, 2)
    expect(far?.source).toEqual({ x: RETINA.w - 66, y: RETINA.h - 66, w: 66, h: 66 })
  })

  it('gives up rather than magnifying a frame smaller than one patch', () => {
    expect(lensView({ x: 5, y: 5 }, { w: 20, h: 20 }, { w: 10, h: 10 }, 1)).toBeNull()
  })
})

describe('what is drawn inside it', () => {
  const sourceCss = { x: 100, y: 200, w: 33, h: 33 }

  it('outlines the hovered element, mapped to lens pixels at 4×', () => {
    const box = { left: 110, top: 205, right: 120, bottom: 213, width: 10, height: 8 }
    expect(outlineInLens(box, sourceCss)).toEqual({ x: 40, y: 20, w: 40, h: 32 })
  })

  it('an element larger than the patch simply runs off the lens — it is not clipped to fit', () => {
    const box = { left: 0, top: 0, right: 1000, bottom: 1000, width: 1000, height: 1000 }
    expect(outlineInLens(box, sourceCss)).toEqual({ x: -400, y: -800, w: 4000, h: 4000 })
  })

  it('marks the pointer`s own point: dead centre normally, off-centre when the patch was shifted', () => {
    expect(pointInLens({ x: 116.5, y: 216.5 }, sourceCss)).toEqual({ x: 66, y: 66 })
    const edge = lensView({ x: 2, y: 2 }, VIEWPORT, RETINA, 2)
    expect(pointInLens({ x: 2, y: 2 }, edge!.sourceCss)).toEqual({ x: 8, y: 8 })
  })
})
