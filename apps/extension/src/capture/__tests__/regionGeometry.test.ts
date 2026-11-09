import { describe, expect, it } from 'vitest'
import {
  MIN_REGION_PX,
  coverage,
  intersectionArea,
  isDiscardableRegion,
  rankIntersecting,
  rectsIntersect,
} from '../regionGeometry'
import type { Rect } from '../../types/target'

const region: Rect = { x: 100, y: 100, w: 200, h: 100 }

describe('rectsIntersect', () => {
  it('counts a partial overlap', () => {
    expect(rectsIntersect(region, { x: 250, y: 150, w: 400, h: 400 })).toBe(true)
  })

  it('counts an element entirely inside the box', () => {
    expect(rectsIntersect(region, { x: 120, y: 120, w: 10, h: 10 })).toBe(true)
  })

  it('counts an element the box sits entirely inside', () => {
    expect(rectsIntersect(region, { x: 0, y: 0, w: 1000, h: 1000 })).toBe(true)
  })

  it('does not count a box that only shares an edge', () => {
    expect(rectsIntersect(region, { x: 300, y: 100, w: 50, h: 100 })).toBe(false)
  })

  it('does not count a box that only shares a corner', () => {
    expect(rectsIntersect(region, { x: 300, y: 200, w: 50, h: 50 })).toBe(false)
  })

  it('does not count a zero-area element inside the box', () => {
    expect(rectsIntersect(region, { x: 150, y: 150, w: 0, h: 40 })).toBe(false)
  })

  it('a zero-area region intersects nothing, not everything', () => {
    expect(rectsIntersect({ x: 150, y: 150, w: 0, h: 0 }, { x: 0, y: 0, w: 500, h: 500 })).toBe(false)
  })

  it('does not count a disjoint element', () => {
    expect(rectsIntersect(region, { x: 600, y: 600, w: 20, h: 20 })).toBe(false)
  })

  it('measures the overlapping area, not either rect', () => {
    expect(intersectionArea(region, { x: 200, y: 150, w: 1000, h: 1000 })).toBe(100 * 50)
  })
})

describe('coverage', () => {
  it('reads a tightly wrapped element: most of the box, most of the element', () => {
    // The reported button: the box traced around it, a hair of padding either side.
    expect(coverage(region, { x: 110, y: 110, w: 180, h: 80 })).toEqual({
      boxCoverage: 0.72,
      selfCoverage: 1,
    })
  })

  it('reads a container: all of the box, almost none of the element', () => {
    // The `main.min-h-screen` that repainted: it CONTAINS the box, the box does not wrap it.
    expect(coverage(region, { x: 0, y: 0, w: 1000, h: 1000 })).toEqual({
      boxCoverage: 1,
      selfCoverage: 0.02,
    })
  })

  it('reads a partial overlap as partial on both axes', () => {
    expect(coverage(region, { x: 200, y: 150, w: 200, h: 100 })).toEqual({
      boxCoverage: 0.25,
      selfCoverage: 0.25,
    })
  })

  it('rounds to 2dp', () => {
    // 33×10 inside a 200×100 box: 330 / 20000 = 0.0165 → 0.02.
    expect(coverage(region, { x: 110, y: 110, w: 33, h: 10 }).boxCoverage).toBe(0.02)
  })

  it('guards a zero-area region — 0/0 must never be NaN', () => {
    expect(coverage({ x: 10, y: 10, w: 0, h: 0 }, { x: 0, y: 0, w: 100, h: 100 })).toEqual({
      boxCoverage: 0,
      selfCoverage: 0,
    })
  })

  it('guards a zero-area element', () => {
    expect(coverage(region, { x: 150, y: 150, w: 0, h: 40 })).toEqual({
      boxCoverage: 0,
      selfCoverage: 0,
    })
  })
})

describe('rankIntersecting', () => {
  const candidates = [
    { item: 'section', rect: { x: 0, y: 0, w: 1000, h: 1000 } },
    { item: 'h3', rect: { x: 110, y: 110, w: 60, h: 20 } },
    { item: 'canvas', rect: { x: 120, y: 140, w: 150, h: 40 } },
    { item: 'footer', rect: { x: 0, y: 900, w: 1000, h: 100 } },
  ]
  const items = (found: { hits: Array<{ item: string }> }) => found.hits.map((hit) => hit.item)

  it('drops what the box does not cross', () => {
    const found = rankIntersecting(region, candidates, 10)
    expect(items(found)).not.toContain('footer')
    expect(found.total).toBe(3)
    expect(found.truncated).toBe(false)
    expect(found.dropped).toBe(0)
  })

  it('puts the best-fitting element first and the page wrapper last', () => {
    expect(items(rankIntersecting(region, candidates, 10))).toEqual(['canvas', 'h3', 'section'])
  })

  it('ranks the element the box wraps ABOVE a clipped sliver and a page container', () => {
    // THE BUG, in coordinates: a box tightly around a button also crossed a caption and
    // the page's main container, and the flat list hid which one was meant.
    const page = [
      { item: 'p.caption', rect: { x: 90, y: 110, w: 40, h: 20 } },
      { item: 'a.button', rect: { x: 110, y: 105, w: 180, h: 90 } },
      { item: 'main', rect: { x: 0, y: 0, w: 1000, h: 1000 } },
    ]
    const found = rankIntersecting(region, page, 10)
    expect(items(found)).toEqual(['a.button', 'p.caption', 'main'])
    expect(found.hits[0]).toEqual({ item: 'a.button', boxCoverage: 0.81, selfCoverage: 1 })
    // A container is distinguishable from the wrapped element by the PAIR of numbers.
    expect(found.hits[2]).toEqual({ item: 'main', boxCoverage: 1, selfCoverage: 0.02 })
  })

  it('keeps document order between equal-fit hits, so two identical drags agree', () => {
    const tied = [
      { item: 'b', rect: { x: 100, y: 100, w: 10, h: 10 } },
      { item: 'a', rect: { x: 200, y: 100, w: 10, h: 10 } },
    ]
    expect(items(rankIntersecting(region, tied, 10))).toEqual(['b', 'a'])
  })

  it('caps the list and SAYS how many it dropped', () => {
    const found = rankIntersecting(region, candidates, 2)
    expect(items(found)).toEqual(['canvas', 'h3'])
    expect(found.total).toBe(3)
    expect(found.truncated).toBe(true)
    expect(found.dropped).toBe(1)
  })

  it('reports an evidence-free region as empty rather than as an error', () => {
    const found = rankIntersecting({ x: 5000, y: 5000, w: 50, h: 50 }, candidates, 10)
    expect(found).toEqual({ hits: [], total: 0, truncated: false, dropped: 0 })
  })
})

describe('isDiscardableRegion', () => {
  it('discards a release that is short on either axis', () => {
    expect(isDiscardableRegion({ x: 0, y: 0, w: MIN_REGION_PX - 1, h: 500 })).toBe(true)
    expect(isDiscardableRegion({ x: 0, y: 0, w: 500, h: MIN_REGION_PX - 1 })).toBe(true)
  })

  it('keeps a release at the threshold', () => {
    expect(isDiscardableRegion({ x: 0, y: 0, w: MIN_REGION_PX, h: MIN_REGION_PX })).toBe(false)
  })
})
