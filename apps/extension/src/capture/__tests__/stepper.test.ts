import { describe, expect, it } from 'vitest'
import {
  INCREMENTS,
  atClamp,
  clamp,
  deltaLabel,
  formatValue,
  parseValue,
  step,
  stepBox,
  toCssValue,
} from '../stepper'

describe('the increment table', () => {
  // These numbers are the design spec's, verbatim. A test that restates them is a test that
  // notices when someone "tidies" them.
  it('matches CHROME_EXTENSION_CAPTURE_SPEC §4.6', () => {
    expect(INCREMENTS.gap).toMatchObject({ step: 4, fine: 1, coarse: 8, min: 0, max: 512, unit: 'px' })
    expect(INCREMENTS['border-radius']).toMatchObject({ step: 2, fine: 1, coarse: 8, min: 0, max: 64 })
    expect(INCREMENTS['font-size']).toMatchObject({ step: 1, fine: 0.5, coarse: 4, min: 8, max: 128 })
    expect(INCREMENTS['line-height']).toMatchObject({ step: 0.05, fine: 0.01, coarse: 0.25, min: 0.8, max: 3 })
    expect(INCREMENTS['letter-spacing']).toMatchObject({ step: 0.01, fine: 0.005, coarse: 0.05, min: -0.1, max: 0.5 })
    expect(INCREMENTS.opacity).toMatchObject({ step: 5, fine: 1, coarse: 25, min: 0, max: 100, unit: '%' })
  })
})

describe('parseValue', () => {
  it('reads a px value with its unit', () => {
    expect(parseValue('24px', 'gap')).toEqual({ n: 24, unit: 'px' })
  })

  it('converts opacity to whole percent — the one place the CSS scale is not the UI scale', () => {
    expect(parseValue('0.8', 'opacity')).toEqual({ n: 80, unit: '%' })
  })

  it('reports a non-px unit rather than silently reinterpreting it as px', () => {
    expect(parseValue('1.5rem', 'padding')).toEqual({ n: 1.5, unit: 'rem' })
    expect(parseValue('50%', 'width')).toEqual({ n: 50, unit: '%' })
  })

  it('is null for a value that is not a number at all', () => {
    expect(parseValue('normal', 'line-height')).toBeNull()
    expect(parseValue('calc(100% - 12px)', 'width')).toBeNull()
    expect(parseValue('', 'gap')).toBeNull()
  })

  it('reads a unitless line-height', () => {
    expect(parseValue('1.5', 'line-height')).toEqual({ n: 1.5, unit: '' })
  })
})

describe('formatValue and toCssValue', () => {
  it('round-trips opacity back to the CSS scale', () => {
    expect(formatValue(80, 'opacity')).toBe('80%')
    expect(toCssValue(80, 'opacity')).toBe('0.8')
  })

  it('keeps line-height unitless', () => {
    expect(formatValue(1.55, 'line-height')).toBe('1.55')
    expect(toCssValue(1.55, 'line-height')).toBe('1.55')
  })

  it('does not print a trailing zero the designer did not ask for', () => {
    expect(formatValue(17, 'font-size')).toBe('17px')
    expect(formatValue(17.5, 'font-size')).toBe('17.5px')
  })
})

describe('step', () => {
  it('uses the plain step, Shift for fine and Alt for coarse', () => {
    expect(step(16, 'gap', 1)).toBe(20)
    expect(step(16, 'gap', 1, 'fine')).toBe(17)
    expect(step(16, 'gap', 1, 'coarse')).toBe(24)
    expect(step(16, 'gap', -1)).toBe(12)
  })

  it('clamps at both ends instead of wrapping or going negative', () => {
    expect(step(2, 'gap', -1)).toBe(0)
    expect(step(510, 'gap', 1)).toBe(512)
    expect(step(9, 'font-size', -1, 'coarse')).toBe(8)
    expect(step(-0.1, 'letter-spacing', -1)).toBe(-0.1)
  })

  it('does not accumulate float noise — twenty line-height steps stay printable', () => {
    let value = 1
    for (let i = 0; i < 20; i++) value = step(value, 'line-height', 1)
    expect(value).toBe(2)
    expect(formatValue(value, 'line-height')).toBe('2')
  })

  it('steps font-weight by 100 and stops at the ends of the axis', () => {
    expect(step(400, 'font-weight', 1)).toBe(500)
    expect(step(900, 'font-weight', 1)).toBe(900)
    expect(step(100, 'font-weight', -1)).toBe(100)
  })
})

describe('atClamp', () => {
  it('reports the button that must stop repeating', () => {
    expect(atClamp(0, 'gap', -1)).toBe(true)
    expect(atClamp(0, 'gap', 1)).toBe(false)
    expect(atClamp(64, 'border-radius', 1)).toBe(true)
  })
})

describe('stepBox', () => {
  it('preserves the difference between sides instead of flattening them', () => {
    expect(stepBox([21, 19, 21, 19], 'padding', 1)).toEqual([25, 23, 25, 23])
  })

  it('lets a side that has hit the floor stop while the others keep moving', () => {
    expect(stepBox([2, 19, 2, 19], 'padding', -1)).toEqual([0, 15, 0, 15])
  })
})

describe('deltaLabel', () => {
  it('is null at zero, so the chip is hidden rather than reading "+0"', () => {
    expect(deltaLabel(16, 16, 'gap')).toBeNull()
  })

  it('signs the delta with a real minus glyph', () => {
    expect(deltaLabel(16, 24, 'gap')).toBe('+8')
    expect(deltaLabel(16, 12, 'gap')).toBe('−4')
  })

  it('reports the delta against the ORIGINAL, not the previous step', () => {
    let value = 16
    for (let i = 0; i < 3; i++) value = step(value, 'gap', 1)
    expect(deltaLabel(16, value, 'gap')).toBe('+12')
  })
})

describe('clamp', () => {
  it('is inclusive of both ends', () => {
    expect(clamp(-40, 'gap')).toBe(0)
    expect(clamp(9999, 'gap')).toBe(512)
    expect(clamp(3, 'line-height')).toBe(3)
  })
})
