import { describe, expect, it } from 'vitest'
import { OVERLAP_TOAST, gapMark, insetLabel, steppableValue } from '../measureMarks'
import type { MeasureMark } from '../measureMarks'
import type { Box } from '../elementWalk'

function box(left: number, top: number, right: number, bottom: number): Box {
  return { left, top, right, bottom, width: right - left, height: bottom - top }
}

describe('gapMark', () => {
  it('produces a gap mark labelled with the rounded number a human reads', () => {
    const { mark } = gapMark(box(0, 0, 100, 40), box(0, 63.5, 100, 100), { a: '.a', b: '.b' })
    expect(mark?.kind).toBe('gap')
    if (mark?.kind !== 'gap') throw new Error('unreachable')
    expect(mark.distance).toBe(23.5)
    expect(mark.label).toBe('24px')
    expect(mark.from).toBe('.a')
    expect(mark.to).toBe('.b')
  })

  it('turns the nested case into a four-sided inset mark, naming outer and inner', () => {
    const { mark } = gapMark(box(0, 0, 200, 100), box(21, 19, 179, 81), { a: '.card', b: '.title' })
    expect(mark?.kind).toBe('inset')
    if (mark?.kind !== 'inset') throw new Error('unreachable')
    expect(mark.label).toBe('19 / 21 / 19 / 21')
    expect(mark.outer).toBe('.card')
    expect(mark.inner).toBe('.title')
  })

  it('names outer and inner by containment, not by click order', () => {
    const { mark } = gapMark(box(21, 19, 179, 81), box(0, 0, 200, 100), { a: '.title', b: '.card' })
    if (mark?.kind !== 'inset') throw new Error('expected inset')
    expect(mark.outer).toBe('.card')
    expect(mark.inner).toBe('.title')
  })

  it('refuses an overlap with no mark, so the caller can keep the anchor', () => {
    const { verdict, mark } = gapMark(box(0, 0, 100, 100), box(50, 50, 150, 150), { a: '.a', b: '.b' })
    expect(verdict.kind).toBe('overlap')
    expect(mark).toBeNull()
    expect(OVERLAP_TOAST).toContain('no gap')
  })
})

/** `size` is no longer made by this build (hover-for-size is the chip now), but stored
 *  packets and older installs still carry it, so the shape stays on the type. */
const storedSize: MeasureMark = { kind: 'size', rect: { x: 10, y: 20, w: 100, h: 40 }, selector: '.plan', label: '100 × 40 px' }

describe('every measurement is anchored to an element', () => {
  it('names an element on every shape — none is a bare rectangle', () => {
    // The rule that took `marquee` out of this family. A Measure mark becomes a `should_be` instruction,
    // and an instruction the resolver cannot anchor to an element is not one.
    const size = storedSize
    const { mark: gap } = gapMark(box(0, 0, 100, 40), box(0, 56, 100, 100), { a: '.a', b: '.b' })
    const { mark: inset } = gapMark(box(0, 0, 200, 100), box(4, 12, 92, 68), { a: '.card', b: '.t' })
    for (const mark of [size, gap, inset]) {
      const named =
        mark?.kind === 'size'
          ? [mark.selector]
          : mark?.kind === 'gap'
            ? [mark.from, mark.to]
            : [mark?.outer, mark?.inner]
      expect(named.every((name) => (name ?? '') !== '')).toBe(true)
    }
  })
})

describe('steppableValue', () => {
  it('offers a stepper for the one-number mark', () => {
    const { mark } = gapMark(box(0, 0, 100, 40), box(0, 56, 100, 100), { a: '.a', b: '.b' })
    expect(steppableValue(mark as never)).toBe(16)
  })

  it('offers none for a four-sided inset — which side would it have guessed?', () => {
    const { mark } = gapMark(box(0, 0, 200, 100), box(4, 12, 92, 68), { a: '.a', b: '.b' })
    expect(steppableValue(mark as never)).toBeNull()
  })

  it('offers none for a size, which is one element’s box and not a property to step', () => {
    expect(steppableValue(storedSize)).toBeNull()
  })
})

describe('insetLabel', () => {
  it('reads top / right / bottom / left, the order CSS already uses', () => {
    expect(insetLabel({ top: 1, right: 2, bottom: 3, left: 4 })).toBe('1 / 2 / 3 / 4')
  })
})
