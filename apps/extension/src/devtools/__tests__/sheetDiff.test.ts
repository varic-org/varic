import { describe, expect, it } from 'vitest'
import { diffInline, diffSheets } from '../sheetDiff'
import { fakeDocument, fakeElementDocument, fakeInlineElement } from '../fakeCssom'
import { snapshotInline } from '../inlineSnapshot'
import { snapshotSheets } from '../sheetSnapshot'

const sheet = (declarations: Record<string, string>, selector = '.plan') =>
  snapshotSheets(fakeDocument([{ href: 'a.css', rules: [{ selector, declarations }] }]))

describe('stylesheet diff', () => {
  it('reports the authored change a designer actually made', () => {
    const result = diffSheets(sheet({ padding: '21px 19px' }), sheet({ padding: '28px 22px' }))
    expect(result.changed).toHaveLength(1)
    expect(result.changed[0].selector).toBe('.plan')
    expect(result.changed[0].diff.authored[0]).toEqual({
      property: 'padding',
      kind: 'changed',
      from: '21px 19px',
      to: '28px 22px',
    })
  })

  it('reports nothing when the value came back to where it started', () => {
    expect(diffSheets(sheet({ padding: '16px' }), sheet({ padding: '16px' })).changed).toEqual([])
  })

  it('does NOT report a rule that only appeared as a change', () => {
    // A DevTools + rule is not enumerable at all, so an appeared rule is almost always the
    // page's own CSS-in-JS. Attributing it to the designer puts somebody else's
    // styled-component in their pull request.
    const before = snapshotSheets(fakeDocument([{ href: 'a.css', rules: [] }]))
    const after = sheet({ color: 'red' }, '.sc-9xf2')
    const result = diffSheets(before, after)
    expect(result.changed).toEqual([])
    expect(result.appeared).toHaveLength(1)
  })

  it('reports a vanished rule separately too', () => {
    const result = diffSheets(sheet({ color: 'red' }), snapshotSheets(fakeDocument([{ href: 'a.css', rules: [] }])))
    expect(result.changed).toEqual([])
    expect(result.vanished).toHaveLength(1)
  })

  it('is unmoved by a rule the page inserted above the one that changed', () => {
    const before = snapshotSheets(
      fakeDocument([{ href: 'a.css', rules: [{ selector: '.plan', declarations: { padding: '16px' } }] }]),
    )
    const after = snapshotSheets(
      fakeDocument([
        {
          href: 'a.css',
          rules: [
            { selector: '.sc-1', declarations: { color: 'red' } },
            { selector: '.plan', declarations: { padding: '24px' } },
          ],
        },
      ]),
    )
    const result = diffSheets(before, after)
    expect(result.changed).toHaveLength(1)
    expect(result.changed[0].selector).toBe('.plan')
  })
})

describe('inline diff — the whitespace trap (spike 1b)', () => {
  const sweep = (element: Element) => snapshotInline(fakeElementDocument([element]))

  it('treats a DevTools reformat of an unchanged value as NOT a change', () => {
    // Chrome writes the attribute back whitespace-formatted. The raw text differs; the parsed
    // declarations do not. Only one of those two is the answer, and it is not the text.
    const spec = { raw: 'padding:30px', declarations: { padding: '30px' } }
    const element = fakeInlineElement(spec)
    const baseline = sweep(element)
    spec.raw = '\n    padding: 30px;\n'
    const result = diffInline(baseline, sweep(element))
    expect(result.changed).toEqual([])
    expect(result.reformatted).toBe(1)
  })

  it('still reports a real edit hiding inside a reformat', () => {
    const spec = { raw: 'padding:30px', declarations: { padding: '30px' } }
    const element = fakeInlineElement(spec)
    const baseline = sweep(element)
    spec.raw = '\n    padding: 44px;\n'
    spec.declarations = { padding: '44px' }
    const result = diffInline(baseline, sweep(element))
    expect(result.changed).toHaveLength(1)
    expect(result.changed[0].diff.authored[0].to).toBe('44px')
  })

  it('reports an element that gained an inline style as an addition', () => {
    const after = fakeInlineElement({ raw: 'gap: 8px', declarations: { gap: '8px' } })
    const result = diffInline(snapshotInline(fakeElementDocument([])), sweep(after))
    expect(result.changed[0].diff.authored[0]).toEqual({
      property: 'gap',
      kind: 'added',
      from: '',
      to: '8px',
    })
  })

  it('reports an element whose inline style was removed entirely', () => {
    const before = fakeInlineElement({ raw: 'gap: 8px', declarations: { gap: '8px' } })
    const result = diffInline(sweep(before), snapshotInline(fakeElementDocument([])))
    expect(result.cleared).toHaveLength(1)
    expect(result.changed[0].diff.authored[0].kind).toBe('removed')
  })

  it('keys by the element, so a node inserted above it is not a page-wide diff', () => {
    const target = fakeInlineElement({ raw: 'padding:30px', declarations: { padding: '30px' } })
    const inserted = fakeInlineElement({ raw: 'color:red', declarations: { color: 'red' } })
    const before = snapshotInline(fakeElementDocument([target]))
    const after = snapshotInline(fakeElementDocument([inserted, target]))
    const result = diffInline(before, after)
    expect(result.changed).toHaveLength(1)
    expect(result.changed[0].element).toBe(inserted)
  })
})
