import { describe, expect, it } from 'vitest'
import { defaultProperty, isMeaningful, propertyOptions, stepperLabel } from '../styleProperties'
import type { MatchedRule } from '../../types/target'

const rule = (declarations: Record<string, string>): MatchedRule => ({
  sheet: '<inline>',
  readable: true,
  selector: '.plan-card',
  specificity: [0, 1, 0],
  declarations,
})

const computed = {
  gap: '16px',
  'padding-top': '28px',
  'padding-right': '22px',
  'padding-bottom': '28px',
  'padding-left': '22px',
  'margin-top': '0px',
  'margin-right': '0px',
  'margin-bottom': '0px',
  'margin-left': '0px',
  'font-size': '15px',
  'border-radius': '0px',
}

describe('propertyOptions', () => {
  it('promotes the properties the CSS actually authors, in the fixed priority order', () => {
    const options = propertyOptions(computed, [rule({ gap: '16px', padding: '28px 22px' })])
    expect(options.slice(0, 2).map((o) => o.property)).toEqual(['gap', 'padding'])
    expect(defaultProperty(options)).toBe('gap')
  })

  it('never HIDES an unauthored property — the designer may want to add one', () => {
    const options = propertyOptions(computed, [rule({ gap: '16px' })])
    const radius = options.find((o) => o.property === 'border-radius')
    expect(radius).toBeDefined()
    expect(radius?.authored).toBe(false)
  })

  it('counts a longhand as authoring its shorthand', () => {
    const options = propertyOptions(computed, [rule({ 'padding-left': '22px' })])
    expect(options.find((o) => o.property === 'padding')?.authored).toBe(true)
  })

  it('demotes an authored property whose resolved value is zero', () => {
    const options = propertyOptions(computed, [rule({ margin: '0' })])
    expect(options[0].property).not.toBe('margin')
  })

  it('collapses four equal sides to one number and keeps two-value symmetry', () => {
    const options = propertyOptions(computed, [rule({ padding: '28px 22px' })])
    const padding = options.find((o) => o.property === 'padding')
    expect(padding?.current).toBe('28px 22px')
    expect(padding?.sidesDiffer).toBe(true)

    const even = propertyOptions({ ...computed, 'padding-right': '28px', 'padding-left': '28px' }, [])
    expect(even.find((o) => o.property === 'padding')?.current).toBe('28px')
    expect(even.find((o) => o.property === 'padding')?.sidesDiffer).toBe(false)
  })

  it('spells all four out when no two sides agree', () => {
    const uneven = propertyOptions(
      { ...computed, 'padding-top': '1px', 'padding-right': '2px', 'padding-bottom': '3px', 'padding-left': '4px' },
      [],
    )
    expect(uneven.find((o) => o.property === 'padding')?.current).toBe('1px 2px 3px 4px')
  })

  it('ignores a rule it was not allowed to read when deciding what is authored', () => {
    const options = propertyOptions(computed, [
      { sheet: 'https://cdn.example.com/a.css', readable: false, reason: 'cross_origin' },
    ])
    expect(options.every((o) => !o.authored)).toBe(true)
    // Nothing is authored, so the row is still offered in priority order and gap leads.
    expect(defaultProperty(options)).toBe('gap')
  })
})

describe('isMeaningful', () => {
  it('rejects the values that carry no change signal', () => {
    expect(isMeaningful('', 'gap')).toBe(false)
    expect(isMeaningful('normal', 'letter-spacing')).toBe(false)
    expect(isMeaningful('none', 'border-radius')).toBe(false)
    expect(isMeaningful('0px', 'gap')).toBe(false)
  })

  it('accepts a non-zero value and anything it cannot parse', () => {
    expect(isMeaningful('16px', 'gap')).toBe(true)
    expect(isMeaningful('calc(100% - 4px)', 'width')).toBe(true)
  })
})

describe('stepperLabel', () => {
  const padding = { property: 'padding', current: '21px 19px', authored: true, sidesDiffer: true }

  it('shows the differing sides when "all" is chosen, so nothing looks flattened', () => {
    expect(stepperLabel(padding, 'all')).toBe('padding (21px 19px)')
  })

  it('names the single side when one is chosen', () => {
    expect(stepperLabel(padding, 'left')).toBe('padding-left')
  })

  it('is the bare property when the sides agree', () => {
    expect(stepperLabel({ ...padding, current: '20px', sidesDiffer: false }, 'all')).toBe('padding')
  })
})
