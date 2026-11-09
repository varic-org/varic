import { describe, expect, it } from 'vitest'
import { EDGE_INSET, POPOVER_GAP, clearPosition, unionBox } from '../overlayGeometry'
import type { Box } from '../../capture/elementWalk'

/**
 * THE DISTANCE POPOVER MUST NOT OPEN ON TOP OF WHAT IT MEASURED. It asks "should this gap be
 * different?" — and it used to be placed against the gap band alone, so it covered the second
 * element and the number between them.
 */
const VIEWPORT = { w: 1100, h: 760 }
const SIZE = { w: 286, h: 420 }

function box(left: number, top: number, right: number, bottom: number): Box {
  return { left, top, right, bottom, width: right - left, height: bottom - top }
}
const overlaps = (at: { left: number; top: number }, b: Box): boolean =>
  at.left < b.right && at.left + SIZE.w > b.left && at.top < b.bottom && at.top + SIZE.h > b.top

describe('the box that holds both measured elements', () => {
  it('spans from the first edge of either to the last', () => {
    expect(unionBox(box(60, 240, 147, 276), box(296, 240, 383, 276))).toEqual(box(60, 240, 383, 276))
    expect(unionBox(box(0, 0, 10, 10), box(50, 80, 90, 100))).toEqual(box(0, 0, 90, 100))
  })
})

describe('a place clear of both measured elements', () => {
  it('is below them when there is room, left edges aligned', () => {
    const both = box(60, 240, 383, 276)
    expect(clearPosition(SIZE, both, VIEWPORT)).toEqual({ left: 60, top: 276 + POPOVER_GAP })
  })

  it('is above them when below has no room', () => {
    const both = box(60, 600, 383, 700)
    expect(clearPosition(SIZE, both, VIEWPORT)).toEqual({ left: 60, top: 600 - POPOVER_GAP - 420 })
  })

  it('is to their right when neither below nor above has room', () => {
    const both = box(60, 200, 383, 600)
    expect(clearPosition(SIZE, both, VIEWPORT)).toEqual({ left: 383 + POPOVER_GAP, top: 200 })
  })

  it('is to their left when only the left has room', () => {
    const both = box(700, 200, 1090, 600)
    expect(clearPosition(SIZE, both, VIEWPORT)).toEqual({ left: 700 - POPOVER_GAP - 286, top: 200 })
  })

  it('covers neither element on any side it picks, and stays inside the window', () => {
    for (const both of [box(60, 240, 383, 276), box(60, 600, 383, 700), box(60, 200, 383, 600), box(700, 200, 1090, 600), box(900, 20, 1090, 60)]) {
      const at = clearPosition(SIZE, both, VIEWPORT)
      expect(at, JSON.stringify(both)).not.toBeNull()
      expect(overlaps(at!, both)).toBe(false)
      expect(at!.left).toBeGreaterThanOrEqual(EDGE_INSET)
      expect(at!.top).toBeGreaterThanOrEqual(EDGE_INSET)
      expect(at!.left + SIZE.w).toBeLessThanOrEqual(VIEWPORT.w - EDGE_INSET)
      expect(at!.top + SIZE.h).toBeLessThanOrEqual(VIEWPORT.h - EDGE_INSET)
    }
  })

  it('says so when no side has room, so the caller falls back to the usual placement', () => {
    expect(clearPosition(SIZE, box(20, 20, 1080, 740), VIEWPORT)).toBeNull()
  })
})
