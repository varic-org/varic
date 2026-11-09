import { describe, expect, it } from 'vitest'
import { expandBlock, expandBox, expandDeclaration, splitValues } from '../longhand'

describe('splitValues', () => {
  it('keeps calc() and var() whole — a naive split shreds both', () => {
    expect(splitValues('calc(100% - 12px) 8px')).toEqual(['calc(100% - 12px)', '8px'])
    expect(splitValues('var(--space-4, 8px) 0')).toEqual(['var(--space-4, 8px)', '0'])
  })

  it('collapses runs of whitespace', () => {
    expect(splitValues('  4px\n  8px  ')).toEqual(['4px', '8px'])
  })
})

describe('expandBox', () => {
  it('implements the CSS 1-2-3-4 rule', () => {
    expect(expandBox(['4px'])).toEqual({ top: '4px', right: '4px', bottom: '4px', left: '4px' })
    expect(expandBox(['4px', '8px'])).toEqual({ top: '4px', right: '8px', bottom: '4px', left: '8px' })
    expect(expandBox(['1px', '2px', '3px'])).toEqual({ top: '1px', right: '2px', bottom: '3px', left: '2px' })
    expect(expandBox(['1px', '2px', '3px', '4px'])).toEqual({ top: '1px', right: '2px', bottom: '3px', left: '4px' })
  })

  it('refuses a value count CSS does not define', () => {
    expect(expandBox(['1px', '2px', '3px', '4px', '5px'])).toBeNull()
    expect(expandBox([])).toBeNull()
  })
})

describe('expandDeclaration', () => {
  it('expands padding and keeps the shorthand alongside it', () => {
    expect(expandDeclaration('padding', '28px 22px')).toEqual({
      padding: '28px 22px',
      'padding-top': '28px',
      'padding-right': '22px',
      'padding-bottom': '28px',
      'padding-left': '22px',
    })
  })

  it('expands gap into its two axes', () => {
    expect(expandDeclaration('gap', '16px 24px')).toEqual({
      gap: '16px 24px',
      'row-gap': '16px',
      'column-gap': '24px',
    })
  })

  it('expands border-radius corner by corner, clockwise from top-left', () => {
    expect(expandDeclaration('border-radius', '10px 4px')).toEqual({
      'border-radius': '10px 4px',
      'border-top-left-radius': '10px',
      'border-top-right-radius': '4px',
      'border-bottom-right-radius': '10px',
      'border-bottom-left-radius': '4px',
    })
  })

  it('leaves the elliptical border-radius form alone rather than guessing at it', () => {
    expect(expandDeclaration('border-radius', '10px / 20px')).toEqual({ 'border-radius': '10px / 20px' })
  })

  it('leaves a property it does not understand untouched', () => {
    expect(expandDeclaration('box-shadow', '0 1px 2px rgba(0,0,0,.2)')).toEqual({
      'box-shadow': '0 1px 2px rgba(0,0,0,.2)',
    })
  })
})

describe('expandBlock', () => {
  it('lets an authored longhand beat the shorthand it follows', () => {
    const block = expandBlock({ padding: '10px', 'padding-left': '32px' })
    expect(block['padding-left']).toBe('32px')
    expect(block['padding-top']).toBe('10px')
    expect(block.padding).toBe('10px')
  })

  it('does not invent longhands for a block that has none', () => {
    expect(expandBlock({ color: 'red' })).toEqual({ color: 'red' })
  })
})
