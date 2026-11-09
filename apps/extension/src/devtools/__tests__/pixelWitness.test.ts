import {
  GEOMETRY_BLIND_SPOTS,
  PIXEL_BLIND_SPOTS,
  invisibleRouteWarning,
  witness,
} from '../pixelWitness'
import { describe, expect, it } from 'vitest'
import { geo, paint, shot } from '../pixelFixture'

const STILL = geo([0, 0, 10, 10])
const TALLER = geo([0, 0, 10, 30])
const clean = shot()
const repainted = paint(clean, { x: 40, y: 60, w: 44, h: 5 }, [51, 51, 51])

/**
 * The composition is the point. Two instruments, different failure directions, and a result
 * that has to say which one answered — because the copy and the caveats downstream differ, and
 * a geometry answer presented as a pixel answer is a stronger claim than we can support.
 */
describe('composing the two witnesses', () => {
  it('reports pixels when a screenshot pair was comparable', () => {
    const w = witness({ geometry: STILL, pixels: clean }, { geometry: STILL, pixels: repainted })
    expect(w.method).toBe('pixels')
    expect(w.moved).toBe(true)
    expect(w.bitmap_unavailable_reason).toBeNull()
  })

  it('catches the repaint-only change that geometry called still — the documented silent miss', () => {
    const w = witness({ geometry: STILL, pixels: clean }, { geometry: STILL, pixels: repainted })
    // Geometry saw nothing at all. The verdict is still "the page changed".
    expect(w.moved_count).toBe(0)
    expect(w.dom_changed).toBe(false)
    expect(w.moved).toBe(true)
  })

  it('falls back to geometry when no screenshot could be taken', () => {
    const w = witness({ geometry: STILL, pixels: null }, { geometry: TALLER, pixels: null })
    expect(w.method).toBe('geometry')
    expect(w.moved).toBe(true)
    expect(w.moved_count).toBe(1)
    expect(w.bitmap_unavailable_reason).toBe('no screenshot was taken')
  })

  it('falls back to geometry when the designer scrolled between Start and Capture', () => {
    const w = witness(
      { geometry: STILL, pixels: shot({ scroll: { x: 0, y: 0 } }) },
      { geometry: TALLER, pixels: shot({ scroll: { x: 0, y: 600 } }) },
    )
    expect(w.method).toBe('geometry')
    expect(w.moved).toBe(true)
    expect(w.bitmap_unavailable_reason).toContain('scrolled')
  })

  it('still reports movement geometry saw OUTSIDE the viewport, which pixels cannot see', () => {
    // The screenshots agree — the change was below the fold. Geometry samples the whole
    // document, so it is not a tie-break: it is the only instrument that could see it.
    const w = witness({ geometry: STILL, pixels: clean }, { geometry: TALLER, pixels: clean })
    expect(w.method).toBe('pixels')
    expect(w.pixels.moved).toBe(false)
    expect(w.moved).toBe(true)
  })

  it('says nothing at all when neither instrument had anything to compare', () => {
    const empty = geo([])
    const w = witness({ geometry: empty, pixels: null }, { geometry: empty, pixels: null })
    expect(w.method).toBe('none')
    expect(w.moved).toBe(false)
  })

  it('agrees with itself: two identical states are not a change under either instrument', () => {
    const w = witness({ geometry: STILL, pixels: clean }, { geometry: STILL, pixels: clean })
    expect(w.moved).toBe(false)
    expect(w.method).toBe('pixels')
  })
})

describe('the blind spots each instrument admits to', () => {
  it('ships the repaint blindness ONLY when pixels could not answer', () => {
    const blind = witness({ geometry: STILL, pixels: null }, { geometry: STILL, pixels: null })
    expect(blind.blind_to).toEqual(GEOMETRY_BLIND_SPOTS)
    expect(blind.blind_to).toContain('box-shadow')
  })

  it('narrows to identity, not detection, once a pixel diff is available', () => {
    const seeing = witness({ geometry: STILL, pixels: clean }, { geometry: STILL, pixels: repainted })
    expect(seeing.blind_to).toEqual(PIXEL_BLIND_SPOTS)
    // The claim "we cannot see a colour change" is FALSE with a screenshot in hand, and a
    // caveat that is false teaches people to skip the whole list.
    expect(seeing.blind_to.join(' ')).not.toContain('box-shadow')
    expect(seeing.blind_to.join(' ')).not.toContain('background-color')
    expect(seeing.blind_to.join(' ')).toContain('+ button')
  })
})

describe('the warning copy', () => {
  it('claims a look, not a movement, when the pixels answered', () => {
    const w = witness({ geometry: STILL, pixels: clean }, { geometry: STILL, pixels: repainted })
    expect(invisibleRouteWarning(w)).toContain('looks different')
  })

  it('claims only what geometry saw when geometry answered', () => {
    const w = witness({ geometry: STILL, pixels: null }, { geometry: TALLER, pixels: null })
    const copy = invisibleRouteWarning(w)
    expect(copy).toContain('1 element moved')
    expect(copy).not.toContain('looks different')
  })

  it('always ends in something to press', () => {
    const w = witness({ geometry: STILL, pixels: clean }, { geometry: STILL, pixels: repainted })
    expect(invisibleRouteWarning(w)).toContain('Capture a region')
  })
})
