import type { Box } from './elementWalk'
import type { Rect } from '../types/target'

/**
 * Measure's arithmetic (§6). Pure, and deliberately the only place any of it lives — the
 * DOM layer above it does nothing but read `getBoundingClientRect()` and draw.
 *
 * ONE DECISION WORTH READING: "snapped" here means SNAPPED TO ELEMENT EDGES, not rounded.
 * `snappedGap` returns the exact distance between the two facing borders; rounding happens
 * once, in `formatPx`, at the moment a human reads it. A number rounded on the way into the
 * packet is a number the resolver cannot un-round, and 15.5px of padding is a real answer to
 * "why does this look off by one".
 */

export interface Point {
  x: number
  y: number
}

export interface Insets {
  top: number
  right: number
  bottom: number
  left: number
}

/** A rect that a containment test may treat as equal within half a device pixel. */
const TOLERANCE = 0.5

export function rectFromBox(box: Box): Rect {
  return { x: box.left, y: box.top, w: box.width, h: box.height }
}

export function boxFromRect(rect: Rect): Box {
  return {
    left: rect.x,
    top: rect.y,
    right: rect.x + rect.w,
    bottom: rect.y + rect.h,
    width: rect.w,
    height: rect.h,
  }
}

/**
 * A drag, in any of the four directions, as a positive-extent rect. Dragging up-and-left is
 * as natural as down-and-right and produces negative width if nobody normalises it — which
 * renders as nothing at all and reads as "the tool ignored me".
 */
export function normalizeDrag(a: Point, b: Point): Rect {
  return {
    x: Math.min(a.x, b.x),
    y: Math.min(a.y, b.y),
    w: Math.abs(b.x - a.x),
    h: Math.abs(b.y - a.y),
  }
}

export function contains(outer: Box, inner: Box): boolean {
  return (
    outer.left <= inner.left + TOLERANCE &&
    outer.top <= inner.top + TOLERANCE &&
    outer.right >= inner.right - TOLERANCE &&
    outer.bottom >= inner.bottom - TOLERANCE
  )
}

export function insetsOf(outer: Box, inner: Box): Insets {
  return {
    top: inner.top - outer.top,
    right: outer.right - inner.right,
    bottom: outer.bottom - inner.bottom,
    left: inner.left - outer.left,
  }
}

export type Gap =
  | {
      kind: 'gap'
      axis: 'x' | 'y'
      /** Exact, unrounded, in CSS px. */
      distance: number
      /** The gap on the OTHER axis, or 0 when the boxes overlap on it. Diagonal pairs have
       * two real gaps and reporting only the dominant one silently discards half the fact. */
      other: number
      /** The band between the facing edges, for drawing the measured line. */
      rect: Rect
    }
  | { kind: 'nested'; insets: Insets; outerIsFirst: boolean; rect: Rect }
  | { kind: 'overlap' }

function spanBetween(aMin: number, aMax: number, bMin: number, bMax: number): [number, number] {
  const lo = Math.max(aMin, bMin)
  const hi = Math.min(aMax, bMax)
  // Overlapping ranges give the band the eye reads the gap across; disjoint ones (a diagonal
  // pair) have no such band, so the line spans the union instead of collapsing to nothing.
  if (hi > lo) return [lo, hi]
  return [Math.min(aMin, bMin), Math.max(aMax, bMax)]
}

/**
 * The edge-to-edge gap between two elements, including the case everybody actually measures.
 *
 * NESTED IS NOT OVERLAP. When one element sits inside the other there is no single gap —
 * there are four, and they are the padding. Reporting "these overlap, there is nothing to
 * measure" for the single most common measurement in interface design would make the mode
 * useless for the thing it exists for (§6.5).
 *
 * Two identical rects resolve to nested-with-zero-insets, first argument outer. That is a
 * fact ("no inset on any side"), and it is deterministic, which "overlap" would also be but
 * less usefully.
 */
export function snappedGap(a: Box, b: Box): Gap {
  if (contains(a, b)) {
    return { kind: 'nested', insets: insetsOf(a, b), outerIsFirst: true, rect: rectFromBox(a) }
  }
  if (contains(b, a)) {
    return { kind: 'nested', insets: insetsOf(b, a), outerIsFirst: false, rect: rectFromBox(b) }
  }

  const gapX = Math.max(b.left - a.right, a.left - b.right)
  const gapY = Math.max(b.top - a.bottom, a.top - b.bottom)
  // STRICTLY negative on both axes. Two elements sitting flush against each other have a gap
  // of exactly 0 and that is a real, useful answer — "are these touching?" is a question
  // people ask. The spec's overlap rule (§6.5) would call that pair an overlap and refuse it.
  if (gapX < 0 && gapY < 0) return { kind: 'overlap' }

  // Both non-negative means a diagonal pair. The dominant axis is the LARGER separation: a
  // box 200px to the right and 3px below is 200px away, and calling that a 3px gap is the
  // kind of confidently-wrong number this whole mode exists to replace.
  const useX = gapY < 0 || gapX >= gapY
  if (useX) {
    const [lo, hi] = spanBetween(a.top, a.bottom, b.top, b.bottom)
    const left = a.right <= b.left ? a.right : b.right
    return {
      kind: 'gap',
      axis: 'x',
      distance: gapX,
      other: Math.max(0, gapY),
      rect: { x: left, y: lo, w: gapX, h: hi - lo },
    }
  }
  const [lo, hi] = spanBetween(a.left, a.right, b.left, b.right)
  const top = a.bottom <= b.top ? a.bottom : b.bottom
  return {
    kind: 'gap',
    axis: 'y',
    distance: gapY,
    other: Math.max(0, gapX),
    rect: { x: lo, y: top, w: hi - lo, h: gapY },
  }
}

/** Rounded exactly once, here, for a human. Never on the way into the packet. */
export function formatPx(n: number): string {
  return `${Math.round(n)}px`
}

export function formatSize(rect: Rect): string {
  return `${Math.round(rect.w)} × ${Math.round(rect.h)}`
}

/** Click jitter, not intent (§6.4). Below this a drag is discarded without a toast. */
export const MIN_DRAG_PX = 6

export function isJitter(rect: Rect, min = MIN_DRAG_PX): boolean {
  return rect.w < min && rect.h < min
}
