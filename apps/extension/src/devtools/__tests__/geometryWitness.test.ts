import { GEOMETRY_BLIND_SPOTS, witness } from '../pixelWitness'
import { compareGeometry, sampleGeometry } from '../geometryWitness'
import { describe, expect, it } from 'vitest'
import { geo as sample } from '../pixelFixture'

/** Geometry alone: the reading with no screenshot behind it. */
const alone = (boxes: number[]) => ({ geometry: sample(boxes), pixels: null })

describe('the geometry witness — the fallback for the route we cannot read', () => {
  it('sees a box that got taller', () => {
    expect(compareGeometry(sample([0, 0, 10, 10]), sample([0, 0, 10, 30])).moved).toBe(1)
  })

  it('sees nothing when nothing moved', () => {
    expect(compareGeometry(sample([0, 0, 10, 10]), sample([0, 0, 10, 10])).moved).toBe(0)
  })

  it('counts each moved element once, not the whole page', () => {
    const before = sample([0, 0, 10, 10, 0, 10, 10, 10])
    const after = sample([0, 0, 10, 10, 0, 12, 10, 10])
    expect(compareGeometry(before, after).moved).toBe(1)
  })

  it('reports a DOM that changed size as its own fact', () => {
    const comparison = compareGeometry(sample([0, 0, 10, 10]), sample([0, 0, 10, 10, 0, 0, 1, 1]))
    expect(comparison.dom_changed).toBe(true)
    expect(comparison.compared).toBe(1)
  })

  it('is measured in document coordinates, so scrolling is not movement', () => {
    const doc = {
      querySelectorAll: () => [{ getBoundingClientRect: () => ({ left: 0, top: 100, width: 10, height: 10 }) }],
    } as unknown as Document
    const scrolled = {
      querySelectorAll: () => [{ getBoundingClientRect: () => ({ left: 0, top: -400, width: 10, height: 10 }) }],
    } as unknown as Document
    const before = sampleGeometry(doc, { scrollX: 0, scrollY: 0 } as Window)
    const after = sampleGeometry(scrolled, { scrollX: 0, scrollY: 500 } as Window)
    expect(compareGeometry(before, after).moved).toBe(0)
  })

  it('ignores sub-pixel jitter', () => {
    const doc = (top: number) =>
      ({
        querySelectorAll: () => [{ getBoundingClientRect: () => ({ left: 0, top, width: 10, height: 10 }) }],
      }) as unknown as Document
    const view = { scrollX: 0, scrollY: 0 } as Window
    expect(compareGeometry(sampleGeometry(doc(10.2), view), sampleGeometry(doc(10.3), view)).moved).toBe(0)
  })
})

describe('what the witness admits it cannot see', () => {
  it('says which instrument answered, and why it was not the stronger one', () => {
    const w = witness(alone([0, 0, 10, 10]), alone([0, 0, 10, 10]))
    expect(w.method).toBe('geometry')
    expect(w.bitmap_unavailable_reason).toBe('no screenshot was taken')
  })

  it('names the changes it is structurally blind to', () => {
    // A + rule that only sets a colour is invisible to both diffs AND to geometry. When no
    // screenshot backs it up, that has to be written down, or an absent warning reads as
    // evidence of no change. `pixelWitness.test.ts` pins the other half: with a screenshot in
    // hand this list must NOT ship, because it is no longer true.
    expect(GEOMETRY_BLIND_SPOTS).toContain('color')
    expect(GEOMETRY_BLIND_SPOTS).toContain('box-shadow')
    expect(witness(alone([0, 0, 10, 10]), alone([0, 0, 10, 10])).blind_to).toEqual(GEOMETRY_BLIND_SPOTS)
  })
})
