import type { Rect } from '../types/target'

/**
 * Region's arithmetic (§7.1, plan §5.3).
 *
 * The load-bearing rule: **a region is never supposed to be evidence-free**. A crop with no
 * DOM behind it is a screenshot in a Slack thread, which is the thing this product replaces.
 * So the rectangle is only half of a region — the other half is every element it crosses,
 * and that is computed here.
 */

export const MIN_REGION_PX = 24

/** Releases under 24×24 are discarded silently (§7.1) — they are a click, not a drag. */
export function isDiscardableRegion(rect: Rect): boolean {
  return rect.w < MIN_REGION_PX || rect.h < MIN_REGION_PX
}

export function intersectionArea(a: Rect, b: Rect): number {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
  const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
  if (w <= 0 || h <= 0) return 0
  return w * h
}

/**
 * Strictly positive overlap. Two boxes that merely share an edge do NOT intersect: a region
 * dragged flush against a card would otherwise "capture" the card next to it, and a list of
 * elements the designer did not point at is worse than a short list.
 */
export function rectsIntersect(a: Rect, b: Rect): boolean {
  return intersectionArea(a, b) > 0
}

export interface Candidate<T> {
  item: T
  rect: Rect
}

/**
 * How much of the box an element fills, and how much of the element the box holds. The two
 * TOGETHER are what tell a wrapped target from a page container: the element a box tightly
 * wraps scores high on BOTH; the `main` that merely contains the box scores ~1.0 on
 * `boxCoverage` and near zero on `selfCoverage`. One number alone cannot make that call —
 * which is exactly how "change background to white" on a button once repainted the page.
 */
export interface Coverage {
  /** intersection area / region area, 2dp — 1.0 means the element covers the whole box. */
  boxCoverage: number
  /** intersection area / element area, 2dp — 1.0 means the box holds the whole element. */
  selfCoverage: number
}

/** Rounded for the wire; salience thresholds live server-side, so 2dp loses nothing. */
function round2(value: number): number {
  return Math.round(value * 100) / 100
}

/** Zero-area guards on both axes: a degenerate box or element covers nothing, ever. */
export function coverage(region: Rect, rect: Rect): Coverage {
  const area = intersectionArea(region, rect)
  const regionArea = region.w * region.h
  const elementArea = rect.w * rect.h
  return {
    boxCoverage: regionArea > 0 ? round2(area / regionArea) : 0,
    selfCoverage: elementArea > 0 ? round2(area / elementArea) : 0,
  }
}

export interface RankedHit<T> extends Coverage {
  item: T
}

export interface Intersecting<T> {
  hits: Array<RankedHit<T>>
  /** How many intersected in total, before the cap. */
  total: number
  truncated: boolean
  dropped: number
}

/**
 * Everything under the box, best fit first.
 *
 * Ordered by DESCENDING fit — `boxCoverage × selfCoverage` — so the element the box wraps
 * sorts first, a sliver the box merely clips sorts after it, and the `section` that wraps
 * the whole page sorts last. The designer's box is a statement about the thing it traces,
 * and a cap that kept the big containers would keep exactly the wrong ones. (This replaced
 * plain ascending intersection area, which put any small clipped element ahead of the
 * element the box was actually drawn around.) Ties keep document order, which makes the
 * list stable across two identical drags.
 */
export function rankIntersecting<T>(
  region: Rect,
  candidates: Array<Candidate<T>>,
  cap: number,
): Intersecting<T> {
  const scored: Array<{ hit: RankedHit<T>; fit: number; index: number }> = []
  const regionArea = region.w * region.h
  candidates.forEach((candidate, index) => {
    const area = intersectionArea(region, candidate.rect)
    if (area <= 0) return
    const elementArea = candidate.rect.w * candidate.rect.h
    // Unrounded for the sort — 2dp ties would shuffle near-equal fits by document order.
    const fit = regionArea > 0 && elementArea > 0 ? (area / regionArea) * (area / elementArea) : 0
    scored.push({ hit: { item: candidate.item, ...coverage(region, candidate.rect) }, fit, index })
  })
  scored.sort((l, r) => (l.fit === r.fit ? l.index - r.index : r.fit - l.fit))
  const hits = scored.slice(0, cap).map((s) => s.hit)
  return {
    hits,
    total: scored.length,
    truncated: scored.length > cap,
    dropped: Math.max(0, scored.length - cap),
  }
}

/** §7.1: when nothing intersects, the popover says so instead of implying evidence. */
export const NO_ELEMENTS_VALUE = 'screenshot only'
export const NO_ELEMENTS_CAUTION =
  'No elements under this box — the agent gets a picture and your words, nothing else.'
