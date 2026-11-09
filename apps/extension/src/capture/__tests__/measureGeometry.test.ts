import { describe, expect, it } from 'vitest'
import {
  contains,
  formatPx,
  formatSize,
  isJitter,
  normalizeDrag,
  snappedGap,
} from '../measureGeometry'
import type { Box } from '../elementWalk'

function box(left: number, top: number, right: number, bottom: number): Box {
  return { left, top, right, bottom, width: right - left, height: bottom - top }
}

describe('normalizeDrag', () => {
  // A drag is as likely to go up-and-left as down-and-right, and an un-normalised rect has
  // negative extent, renders as nothing, and reads as "the tool ignored me".
  const cases: Array<[string, { x: number; y: number }, { x: number; y: number }]> = [
    ['down-right', { x: 10, y: 20 }, { x: 60, y: 100 }],
    ['down-left', { x: 60, y: 20 }, { x: 10, y: 100 }],
    ['up-right', { x: 10, y: 100 }, { x: 60, y: 20 }],
    ['up-left', { x: 60, y: 100 }, { x: 10, y: 20 }],
  ]
  for (const [name, from, to] of cases) {
    it(`gives the same positive rect dragging ${name}`, () => {
      expect(normalizeDrag(from, to)).toEqual({ x: 10, y: 20, w: 50, h: 80 })
    })
  }

  it('keeps fractional extents rather than rounding them into the rect', () => {
    expect(normalizeDrag({ x: 0.25, y: 0 }, { x: 10.75, y: 4 })).toEqual({ x: 0.25, y: 0, w: 10.5, h: 4 })
  })

  it('a zero-length drag is a zero rect, not a negative one', () => {
    expect(normalizeDrag({ x: 5, y: 5 }, { x: 5, y: 5 })).toEqual({ x: 5, y: 5, w: 0, h: 0 })
  })
})

describe('snappedGap — the nested case, which is padding', () => {
  it('reports four insets, not "overlap"', () => {
    const outer = box(0, 0, 200, 100)
    const inner = box(21, 19, 179, 81)
    const gap = snappedGap(outer, inner)
    expect(gap.kind).toBe('nested')
    if (gap.kind !== 'nested') throw new Error('unreachable')
    expect(gap.insets).toEqual({ top: 19, right: 21, bottom: 19, left: 21 })
    expect(gap.outerIsFirst).toBe(true)
  })

  it('does not care which of the two was clicked first', () => {
    const outer = box(0, 0, 200, 100)
    const inner = box(10, 30, 150, 60)
    const forward = snappedGap(outer, inner)
    const backward = snappedGap(inner, outer)
    expect(forward.kind).toBe('nested')
    expect(backward.kind).toBe('nested')
    if (forward.kind !== 'nested' || backward.kind !== 'nested') throw new Error('unreachable')
    expect(backward.insets).toEqual(forward.insets)
    expect(backward.outerIsFirst).toBe(false)
  })

  it('reports asymmetric padding side by side, un-averaged', () => {
    const gap = snappedGap(box(0, 0, 100, 100), box(4, 12, 92, 68))
    if (gap.kind !== 'nested') throw new Error('expected nested')
    expect(gap.insets).toEqual({ top: 12, right: 8, bottom: 32, left: 4 })
  })

  it('treats two identical rects as nested with zero insets', () => {
    const gap = snappedGap(box(0, 0, 50, 50), box(0, 0, 50, 50))
    if (gap.kind !== 'nested') throw new Error('expected nested')
    expect(gap.insets).toEqual({ top: 0, right: 0, bottom: 0, left: 0 })
  })
})

describe('snappedGap — separated boxes', () => {
  it('measures a vertical gap across the band the two share horizontally', () => {
    const gap = snappedGap(box(0, 0, 100, 40), box(20, 64, 120, 100))
    if (gap.kind !== 'gap') throw new Error('expected gap')
    expect(gap.axis).toBe('y')
    expect(gap.distance).toBe(24)
    expect(gap.rect).toEqual({ x: 20, y: 40, w: 80, h: 24 })
  })

  it('measures a horizontal gap regardless of click order', () => {
    const a = box(0, 0, 100, 50)
    const b = box(116, 10, 200, 40)
    expect(snappedGap(a, b)).toEqual(snappedGap(b, a))
    const gap = snappedGap(b, a)
    if (gap.kind !== 'gap') throw new Error('expected gap')
    expect(gap.axis).toBe('x')
    expect(gap.distance).toBe(16)
  })

  it('keeps a fractional gap exact — rounding is for display only', () => {
    const gap = snappedGap(box(0, 0, 100, 20), box(115.5, 0, 200, 20))
    if (gap.kind !== 'gap') throw new Error('expected gap')
    expect(gap.distance).toBe(15.5)
    expect(formatPx(gap.distance)).toBe('16px')
  })

  it('takes the LARGER separation for a diagonal pair and still reports the other', () => {
    const gap = snappedGap(box(0, 0, 100, 100), box(300, 103, 400, 200))
    if (gap.kind !== 'gap') throw new Error('expected gap')
    expect(gap.axis).toBe('x')
    expect(gap.distance).toBe(200)
    expect(gap.other).toBe(3)
  })
})

describe('snappedGap — overlap', () => {
  it('refuses a partial overlap on both axes', () => {
    expect(snappedGap(box(0, 0, 100, 100), box(50, 50, 150, 150)).kind).toBe('overlap')
  })

  // The spec's rule is "overlap on both axes"; two elements sitting flush are neither
  // overlapping nor un-measurable, and 0px is the answer to "are these touching?".
  it('reports flush-adjacent elements as a 0px gap rather than refusing them', () => {
    const gap = snappedGap(box(0, 0, 100, 100), box(100, 0, 200, 100))
    expect(gap.kind).toBe('gap')
    if (gap.kind !== 'gap') throw new Error('unreachable')
    expect(gap.axis).toBe('x')
    expect(gap.distance).toBe(0)
  })
})

describe('contains and helpers', () => {
  it('tolerates half a pixel, which is what a subpixel layout costs', () => {
    expect(contains(box(0, 0, 100, 100), box(-0.4, 0, 100, 100))).toBe(true)
    expect(contains(box(0, 0, 100, 100), box(-2, 0, 100, 100))).toBe(false)
  })

  it('formats a size without inventing precision', () => {
    expect(formatSize({ x: 0, y: 0, w: 411.6, h: 96.2 })).toBe('412 × 96')
  })

  it('discards a drag only when BOTH extents are jitter', () => {
    expect(isJitter({ x: 0, y: 0, w: 4, h: 3 })).toBe(true)
    expect(isJitter({ x: 0, y: 0, w: 200, h: 2 })).toBe(false)
  })
})
