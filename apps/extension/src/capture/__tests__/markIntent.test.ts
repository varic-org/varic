import { describe, expect, it } from 'vitest'
import {
  NO_MEASUREMENT_CAUTION,
  cautionFor,
  defaultDisposition,
  marksAreMeasured,
  regionIsMeasured,
} from '../markIntent'

describe('the defaulting rule — plan §5.5', () => {
  it('defaults a measured mark to Instruction', () => {
    expect(defaultDisposition(true)).toBe('instruction')
  })

  it('defaults an unmeasured mark to Note only', () => {
    // A scribble with the words "make this look better" must not default to a code change.
    expect(defaultDisposition(false)).toBe('note')
  })
})

describe('what counts as measured', () => {
  it('a snapped gap does', () => {
    expect(marksAreMeasured([{ kind: 'gap' }])).toBe(true)
  })

  it('a drawn box does — its number is the real size of what it frames', () => {
    expect(marksAreMeasured([{ kind: 'rect' }])).toBe(true)
  })

  it('a measured arrow does', () => {
    expect(marksAreMeasured([{ kind: 'arrow' }])).toBe(true)
  })

  it('freehand alone does not', () => {
    expect(marksAreMeasured([{ kind: 'pen' }, { kind: 'pen' }])).toBe(false)
  })

  it('one arrow among scribbles is enough', () => {
    expect(marksAreMeasured([{ kind: 'pen' }, { kind: 'arrow' }])).toBe(true)
  })

  it('an empty mark set is not measured', () => {
    expect(marksAreMeasured([])).toBe(false)
  })

  it("a region's evidence is the elements under it, not its rectangle", () => {
    expect(regionIsMeasured(3)).toBe(true)
    expect(regionIsMeasured(0)).toBe(false)
  })
})

describe('end to end: what each mode defaults to', () => {
  it('a mark set that is all freehand opens on Note only', () => {
    expect(defaultDisposition(marksAreMeasured([{ kind: 'pen' }]))).toBe('note')
  })

  it('one measured mark beside the freehand makes it default to Instruction', () => {
    expect(defaultDisposition(marksAreMeasured([{ kind: 'pen' }, { kind: 'arrow' }]))).toBe('instruction')
  })

  it('a region over a canvas with no DOM under it opens on Note only', () => {
    expect(defaultDisposition(regionIsMeasured(0))).toBe('note')
  })
})

describe('the caution row', () => {
  it('appears only when Instruction is chosen with nothing measured', () => {
    expect(cautionFor('instruction', false)).toBe(NO_MEASUREMENT_CAUTION)
  })

  it('stays away from a measured Instruction', () => {
    expect(cautionFor('instruction', true)).toBeNull()
  })

  it('stays away from Note only, measured or not', () => {
    expect(cautionFor('note', false)).toBeNull()
    expect(cautionFor('note', true)).toBeNull()
  })
})
