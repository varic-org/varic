import { describe, expect, it } from 'vitest'
import { fakeStyle } from '../fakeCssom'
import { DECLARATION_BUDGET, snapshotSheets } from '../sheetSnapshot'
import { fakeDocument } from '../fakeCssom'
import { readabilityOf } from '../readabilityReport'

describe('the stylesheet baseline', () => {
  it('reads declarations out of every readable sheet', () => {
    const doc = fakeDocument([
      { href: 'https://app.example/app.css', rules: [{ selector: '.plan', declarations: { padding: '21px 19px' } }] },
    ])
    const snapshot = snapshotSheets(doc)
    expect(snapshot.declaration_count).toBe(1)
    expect([...snapshot.rules.values()][0]).toMatchObject({
      sheet: 'https://app.example/app.css',
      selector: '.plan',
      declarations: { padding: '21px 19px' },
    })
  })

  it('recurses into @media and friends — a baseline that stops at the top level undercounts', () => {
    const doc = fakeDocument([
      {
        rules: [
          { selector: '.a', declarations: { color: 'red' } },
          { group: [{ selector: '.b', declarations: { color: 'blue', gap: '2px' } }] },
        ],
      },
    ])
    const snapshot = snapshotSheets(doc)
    expect(snapshot.declaration_count).toBe(3)
    expect([...snapshot.rules.values()].map((r) => r.selector)).toEqual(['.a', '.b'])
  })

  it('marks a sheet that throws as unreadable and keeps going', () => {
    // The measured 31% path. stripe.com is 5/5 of these; linear.app is 51/85.
    const doc = fakeDocument([
      { href: 'https://b.stripecdn.com/a.css', blocked: true },
      { href: 'https://b.stripecdn.com/b.css', blocked: true },
      { href: 'https://app.example/ok.css', rules: [{ selector: '.x', declarations: { gap: '1px' } }] },
    ])
    const snapshot = snapshotSheets(doc)
    expect(snapshot.sheets.filter((s) => !s.readable)).toHaveLength(2)
    expect(snapshot.sheets[0].reason).toBe('cross_origin')
    expect(snapshot.rules.size).toBe(1)
  })

  it('separates disabled from cross-origin — they are different facts', () => {
    const doc = fakeDocument([{ href: 'https://x/y.css', disabled: true, rules: [] }])
    expect(snapshotSheets(doc).sheets[0].reason).toBe('disabled')
  })

  it('gives a page whose CSS is entirely unreadable ZERO rules and says so', () => {
    const doc = fakeDocument([{ href: 'https://b.stripecdn.com/a.css', blocked: true }])
    const snapshot = snapshotSheets(doc)
    expect(snapshot.rules.size).toBe(0)
    expect(readabilityOf(snapshot).level).toBe('none')
  })

  it('flags going over the declaration budget without dropping anything', () => {
    const declarations: Record<string, string> = {}
    for (let i = 0; i <= DECLARATION_BUDGET; i++) declarations[`--v${i}`] = '1px'
    const doc = fakeDocument([{ rules: [{ selector: '.big', declarations }] }])
    const snapshot = snapshotSheets(doc)
    expect(snapshot.over_budget).toBe(true)
    // Nothing truncated: a baseline that silently stopped reading turns a missed edit into
    // "nothing changed", which is the failure the whole readability tally exists to prevent.
    expect(snapshot.declaration_count).toBe(DECLARATION_BUDGET + 1)
  })
})

describe('rule identity across two snapshots', () => {
  it('survives the page inserting a rule above it (styled-components at runtime)', () => {
    const target = { selector: '.plan', declarations: { padding: '16px' } }
    const before = snapshotSheets(fakeDocument([{ href: 'a.css', rules: [target] }]))
    const after = snapshotSheets(
      fakeDocument([
        { href: 'a.css', rules: [{ selector: '.sc-9xf2', declarations: { color: 'red' } }, target] },
      ]),
    )
    // Index-keyed, this would report every rule in the sheet as changed.
    expect([...after.rules.keys()]).toContain([...before.rules.keys()][0])
  })

  it('gives a selector declared twice in one sheet two distinct keys', () => {
    const snapshot = snapshotSheets(
      fakeDocument([
        {
          href: 'a.css',
          rules: [
            { selector: '.btn', declarations: { color: 'red' } },
            { selector: '.btn', declarations: { color: 'blue' } },
          ],
        },
      ]),
    )
    expect(snapshot.rules.size).toBe(2)
  })
})

describe('a style rule that also has cssRules (CSS Nesting)', () => {
  /**
   * Current Chrome gives EVERY CSSStyleRule its own `cssRules` list — present and empty on an
   * ordinary rule — because CSS Nesting needs it. Treating "has cssRules" as "is a grouping
   * rule" skipped every style rule on every real page: sheets read fine, readability said
   * "all readable", and `declaration_count` was 0, so a genuine DevTools edit reported
   * "nothing changed". Every test here passed while that was true, because the fake did not
   * model nesting. This is that fake corrected.
   */
  function nestingRule(selector: string, decls: Record<string, string>, children: unknown[] = []) {
    return {
      selectorText: selector,
      style: fakeStyle(decls),
      // The property real Chrome has and the old fake did not.
      cssRules: Object.assign([...children], { length: children.length }),
    }
  }

  function docWith(rules: unknown[]) {
    return {
      styleSheets: Object.assign(
        [{ href: 'a.css', disabled: false, get cssRules() { return Object.assign([...rules], { length: rules.length }) } }],
        { length: 1 },
      ),
    } as unknown as Document
  }

  it('reads declarations off a style rule that carries an empty cssRules list', () => {
    const snap = snapshotSheets(docWith([nestingRule('.plan', { padding: '21px 19px' })]))
    expect(snap.declaration_count).toBe(1)
    expect([...snap.rules.values()][0].declarations).toEqual({ padding: '21px 19px' })
  })

  it('reads BOTH the outer rule and its nested child', () => {
    const child = nestingRule('&:hover', { color: 'red' })
    const snap = snapshotSheets(docWith([nestingRule('.cta', { padding: '10px' }, [child])]))
    const selectors = [...snap.rules.values()].map((r) => r.selector).sort()
    expect(selectors).toEqual(['&:hover', '.cta'])
    expect(snap.declaration_count).toBe(2)
  })
})
