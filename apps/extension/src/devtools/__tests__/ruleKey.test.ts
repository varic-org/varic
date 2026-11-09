import { createKeyer, hashDeclarations, selectorOfKey, sheetOfKey } from '../ruleKey'
import { describe, expect, it } from 'vitest'

describe('rule keys', () => {
  it('gives the same rule the same key in two sweeps', () => {
    const a = createKeyer()({ sheet: 'a.css', selector: '.plan' })
    const b = createKeyer()({ sheet: 'a.css', selector: '.plan' })
    expect(a).toBe(b)
  })

  it('separates the same selector in two different sheets', () => {
    const key = createKeyer()
    expect(key({ sheet: 'a.css', selector: '.plan' })).not.toBe(
      key({ sheet: 'b.css', selector: '.plan' }),
    )
  })

  it('separates a selector declared twice in one sheet, in source order', () => {
    const key = createKeyer()
    expect(key({ sheet: 'a.css', selector: '.btn' })).toBe('a.css||.btn||0')
    expect(key({ sheet: 'a.css', selector: '.btn' })).toBe('a.css||.btn||1')
  })

  it('reads back the parts a diff needs to report a change', () => {
    const key = createKeyer()({ sheet: 'https://x/a.css', selector: '.plan > .row' })
    expect(sheetOfKey(key)).toBe('https://x/a.css')
    expect(selectorOfKey(key)).toBe('.plan > .row')
  })
})

describe('declaration hashing', () => {
  it('is insensitive to property insertion order', () => {
    expect(hashDeclarations({ a: '1', b: '2' })).toBe(hashDeclarations({ b: '2', a: '1' }))
  })

  it('changes when a value changes', () => {
    expect(hashDeclarations({ padding: '16px' })).not.toBe(hashDeclarations({ padding: '24px' }))
  })

  it('changes when a property is added', () => {
    expect(hashDeclarations({ padding: '16px' })).not.toBe(
      hashDeclarations({ padding: '16px', gap: '0' }),
    )
  })

  it('does not confuse a property/value split — `a:bc` is not `ab:c`', () => {
    expect(hashDeclarations({ a: 'bc' })).not.toBe(hashDeclarations({ ab: 'c' }))
  })
})
