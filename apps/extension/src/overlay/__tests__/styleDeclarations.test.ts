import { describe, expect, it } from 'vitest'
import { declarationsFrom } from '../styleDeclarations'

const pad = { property: 'padding', side: 'all', from: '16px', to: '24px', delta: 8 }
const marg = { property: 'margin', side: 'all', from: '0px', to: '12px', delta: 12 }
const untouched = { property: 'gap', from: '8px', to: '8px', delta: 0 }

describe('what a mark carries', () => {
  it('is nothing when nothing was touched', () => {
    expect(declarationsFrom([untouched], [])).toBeNull()
  })

  it('KEEPS BOTH when two properties were changed', () => {
    // The whole point: padding then margin submits padding AND margin.
    const change = declarationsFrom([pad, marg], [])
    expect(change?.declarations?.map((d) => d.property)).toEqual(['padding', 'margin'])
  })

  it('drops the ones that were opened but left alone', () => {
    const change = declarationsFrom([pad, untouched, marg], [])
    expect(change?.declarations?.map((d) => d.property)).toEqual(['padding', 'margin'])
  })

  it('mirrors the first declaration into the flat fields', () => {
    // Every reader older than `declarations` looks at these; blanking them would blank the
    // summary line on marks that used to have one.
    const change = declarationsFrom([pad, marg], [])
    expect(change).toMatchObject({ kind: 'style', property: 'padding', from: '16px', to: '24px', side: 'all' })
  })

  it('keeps the order the designer touched them in', () => {
    expect(declarationsFrom([marg, pad], [])?.declarations?.[0].property).toBe('margin')
  })
})

describe('a hand-typed property', () => {
  it('rides the same mark, marked as typed', () => {
    const change = declarationsFrom([pad], [['border-radius', '8px']])
    expect(change?.declarations).toHaveLength(2)
    expect(change?.declarations?.[1]).toMatchObject({ property: 'border-radius', to: '8px', manual: true })
  })

  it('states no `from`, because the element had no such value', () => {
    // An invented before-and-after would read as fact in the PR body.
    expect(declarationsFrom([], [['border-radius', '8px']])?.declarations?.[0].from).toBe('')
  })

  it('is enough on its own', () => {
    const change = declarationsFrom([untouched], [['color', 'red']])
    expect(change?.property).toBe('color')
    expect(change?.declarations).toHaveLength(1)
  })

  it('never carries a delta it cannot know', () => {
    expect(declarationsFrom([], [['color', 'red']])?.declarations?.[0].delta).toBe(0)
  })
})
