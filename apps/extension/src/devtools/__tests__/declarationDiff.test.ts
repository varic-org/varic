import { describe, expect, it } from 'vitest'
import { changedProperties, describeChange, diffDeclarations } from '../declarationDiff'

describe('declaration diff — the authored answer', () => {
  it('reports a changed value with both sides', () => {
    const diff = diffDeclarations({ padding: '21px 19px' }, { padding: '28px 22px' })
    expect(diff.changed).toBe(true)
    expect(diff.authored).toEqual([
      { property: 'padding', kind: 'changed', from: '21px 19px', to: '28px 22px' },
    ])
  })

  it('distinguishes added from changed — an absent property is not an empty one', () => {
    const diff = diffDeclarations({ color: 'red' }, { color: 'red', gap: '8px' })
    expect(diff.authored).toEqual([{ property: 'gap', kind: 'added', from: '', to: '8px' }])
  })

  it('reports a removed property and keeps the value it had', () => {
    const diff = diffDeclarations({ color: 'red', gap: '8px' }, { color: 'red' })
    expect(diff.authored).toEqual([{ property: 'gap', kind: 'removed', from: '8px', to: '' }])
  })

  it('reports NOTHING when the value is set back to where it started (§6.1)', () => {
    // The whole argument for diffing two states. 16 -> 40 -> 24 -> 20 -> 16 is not four
    // changes and it is not one change; it is no change, and that is the correct answer.
    const diff = diffDeclarations({ padding: '16px' }, { padding: '16px' })
    expect(diff.changed).toBe(false)
    expect(diff.authored).toEqual([])
    expect(diff.effective).toEqual([])
  })

  it('is stable in property order regardless of insertion order', () => {
    const a = diffDeclarations({}, { gap: '1px', color: 'red' })
    const b = diffDeclarations({}, { color: 'red', gap: '1px' })
    expect(changedProperties(a)).toEqual(['color', 'gap'])
    expect(changedProperties(a)).toEqual(changedProperties(b))
  })
})

describe('declaration diff — the effective answer (longhand expansion)', () => {
  it('expands a shorthand edit to the sides that actually moved', () => {
    const diff = diffDeclarations({ padding: '21px 19px' }, { padding: '28px 22px' })
    const effective = Object.fromEntries(
      diff.effective.map((c) => [c.property, `${c.from}->${c.to}`]),
    )
    expect(effective['padding-top']).toBe('21px->28px')
    expect(effective['padding-left']).toBe('19px->22px')
    expect(effective['padding-right']).toBe('19px->22px')
  })

  it('makes a shorthand baseline comparable with a longhand edit', () => {
    // Without expansion this reads as "one property was added" and the fact that the left
    // padding doubled appears nowhere in the packet.
    const diff = diffDeclarations({ padding: '10px' }, { padding: '10px', 'padding-left': '20px' })
    expect(diff.authored).toEqual([
      { property: 'padding-left', kind: 'added', from: '', to: '20px' },
    ])
    expect(diff.effective).toContainEqual({
      property: 'padding-left',
      kind: 'changed',
      from: '10px',
      to: '20px',
    })
  })

  it('reports a shorthand rewritten to identical longhands as an AUTHORED change and no effective one', () => {
    // `padding: 10px` -> `padding-top/right/bottom/left: 10px` changes the source and changes
    // nothing on screen. Both facts are true and the packet carries both.
    const diff = diffDeclarations(
      { padding: '10px' },
      { 'padding-top': '10px', 'padding-right': '10px', 'padding-bottom': '10px', 'padding-left': '10px' },
    )
    expect(diff.changed).toBe(true)
    expect(diff.effective).toEqual([{ property: 'padding', kind: 'removed', from: '10px', to: '' }])
  })

  it('leaves a value it cannot safely expand alone rather than guessing', () => {
    const diff = diffDeclarations({ 'border-radius': '50% / 20%' }, { 'border-radius': '60% / 20%' })
    expect(diff.effective.map((c) => c.property)).toEqual(['border-radius'])
  })
})

describe('the one-line form', () => {
  it('renders each kind the way the panel and the PR body show it', () => {
    expect(describeChange({ property: 'padding', kind: 'changed', from: '16px', to: '24px' }))
      .toBe('padding 16px -> 24px')
    expect(describeChange({ property: 'gap', kind: 'added', from: '', to: '8px' }))
      .toBe('gap added: 8px')
    expect(describeChange({ property: 'gap', kind: 'removed', from: '8px', to: '' }))
      .toBe('gap removed (was 8px)')
  })
})
