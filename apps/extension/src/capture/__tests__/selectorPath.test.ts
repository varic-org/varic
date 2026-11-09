import { describe, expect, it } from 'vitest'
import { asElement, fake, flatten, uniquenessOracle } from '../fakeDom'
import {
  buildCss,
  buildSelectors,
  buildStable,
  buildXPath,
  escapeIdent,
  isVolatileClass,
  nthOfType,
  segmentFor,
  stableToken,
} from '../selectorPath'

function tree() {
  return fake({
    tag: 'main',
    attrs: { id: 'app' },
    children: [
      {
        tag: 'section',
        classes: ['plans'],
        children: [
          { tag: 'div', classes: ['plan-card'], attrs: { 'data-testid': 'plan' } },
          { tag: 'div', classes: ['plan-card'], attrs: { 'data-testid': 'plan' } },
          { tag: 'div', classes: ['plan-card', 'plan-card--featured'], attrs: { id: 'pro' } },
        ],
      },
    ],
  })
}

function find(root: ReturnType<typeof fake>, predicate: (el: ReturnType<typeof fake>) => boolean) {
  const hit = flatten(root).find(predicate)
  if (hit === undefined) throw new Error('fixture element not found')
  return hit
}

describe('escapeIdent', () => {
  it('escapes characters a Tailwind class routinely contains', () => {
    expect(escapeIdent('md:w-1/2')).toBe('md\\:w-1\\/2')
  })

  it('escapes a leading digit, which is otherwise an invalid identifier', () => {
    expect(escapeIdent('2xl')).toBe('\\32 xl')
  })
})

describe('isVolatileClass', () => {
  it('rejects a build hash so a selector is not pinned to one deploy', () => {
    expect(isVolatileClass('css-1a2b3c4')).toBe(true)
    expect(isVolatileClass('Button__root___3xKp9')).toBe(true)
  })

  it('keeps a hand-written class', () => {
    expect(isVolatileClass('plan-card')).toBe(false)
    expect(isVolatileClass('btn-primary')).toBe(false)
  })
})

describe('stableToken', () => {
  it('prefers an id, then a test attribute, then an aria pair', () => {
    expect(stableToken(asElement(fake({ tag: 'div', attrs: { id: 'pro', 'data-testid': 'x' } })))).toBe('#pro')
    expect(stableToken(asElement(fake({ tag: 'div', attrs: { 'data-testid': 'x' } })))).toBe('[data-testid="x"]')
    expect(
      stableToken(asElement(fake({ tag: 'button', attrs: { role: 'tab', 'aria-label': 'Plans' } }))),
    ).toBe('button[role="tab"][aria-label="Plans"]')
  })

  it('is null when nothing survives a rebuild — a class is not a stable handle', () => {
    expect(stableToken(asElement(fake({ tag: 'div', classes: ['plan-card'] })))).toBeNull()
  })

  it('refuses a hashed id, which looks stable and is not', () => {
    expect(stableToken(asElement(fake({ tag: 'div', attrs: { id: 'radix-1f4e9a2' } })))).toBeNull()
  })
})

describe('segmentFor', () => {
  it('falls back to nth-of-type only when there is no class and no token', () => {
    const root = fake({ tag: 'ul', children: [{ tag: 'li' }, { tag: 'li' }] })
    expect(segmentFor(asElement(root.children[1]))).toBe('li:nth-of-type(2)')
  })

  it('drops volatile classes rather than emitting a selector pinned to a build', () => {
    const el = fake({ tag: 'div', classes: ['css-1a2b3c4', 'plan-card'] })
    expect(segmentFor(asElement(el))).toBe('div.plan-card')
  })
})

describe('buildCss', () => {
  it('stops at the element itself when that is already unique', () => {
    const root = tree()
    const featured = find(root, (el) => el.__attrs.id === 'pro')
    expect(buildCss(asElement(featured), { isUnique: uniquenessOracle(root) })).toBe('#pro')
  })

  it('climbs until the path is unique', () => {
    const root = fake({
      tag: 'main',
      children: [
        { tag: 'header', children: [{ tag: 'a', classes: ['cta'] }] },
        { tag: 'footer', children: [{ tag: 'a', classes: ['cta'] }] },
      ],
    })
    const footerLink = find(root, (el) => el.parentElement?.tagName === 'FOOTER')
    expect(buildCss(asElement(footerLink), { isUnique: uniquenessOracle(root) })).toBe(
      'footer:nth-of-type(1) > a.cta',
    )
  })

  it('returns the best AMBIGUOUS path rather than nothing when nothing disambiguates', () => {
    const root = fake({ tag: 'ul', children: [{ tag: 'li', classes: ['row'] }, { tag: 'li', classes: ['row'] }] })
    const first = find(root, (el) => el.tagName === 'LI')
    const css = buildCss(asElement(first), { isUnique: () => false })
    // Ambiguous plus siblings.count is still usable evidence; '' is not.
    expect(css.length).toBeGreaterThan(0)
    expect(css.endsWith('li.row')).toBe(true)
  })
})

describe('buildStable', () => {
  it('is ABSENT when the element carries no stable handle of its own', () => {
    const root = tree()
    const section = find(root, (el) => el.tagName === 'SECTION')
    expect(buildStable(asElement(section), { isUnique: uniquenessOracle(root) })).toBeUndefined()
  })

  it('is ABSENT when a shared data-testid cannot be disambiguated from stable parts alone', () => {
    const root = tree()
    const firstPlan = find(root, (el) => el.__attrs['data-testid'] === 'plan')
    // Three cards, two sharing the testid, and the only ancestor with a token is #app —
    // which does not separate them. Absent is the honest answer; an ambiguous css_stable
    // would be indistinguishable from one that resolves.
    expect(buildStable(asElement(firstPlan), { isUnique: uniquenessOracle(root) })).toBeUndefined()
  })

  it('prefixes ONE stable ancestor when that makes the element unique', () => {
    const root = fake({
      tag: 'main',
      children: [
        { tag: 'div', attrs: { id: 'a' }, children: [{ tag: 'p', attrs: { 'data-testid': 'total' } }] },
        { tag: 'div', attrs: { id: 'b' }, children: [{ tag: 'p', attrs: { 'data-testid': 'total' } }] },
      ],
    })
    const inB = find(root, (el) => el.parentElement?.__attrs.id === 'b')
    expect(buildStable(asElement(inB), { isUnique: uniquenessOracle(root) })).toBe('#b [data-testid="total"]')
  })
})

describe('buildXPath and buildSelectors', () => {
  it('produces a positional path that always exists', () => {
    const root = tree()
    const featured = find(root, (el) => el.__attrs.id === 'pro')
    expect(buildXPath(asElement(featured))).toBe('/main[1]/section[1]/div[3]')
  })

  it('omits css_stable rather than emitting an empty string', () => {
    const root = tree()
    const section = find(root, (el) => el.tagName === 'SECTION')
    const selectors = buildSelectors(asElement(section), { isUnique: uniquenessOracle(root) })
    expect('css_stable' in selectors).toBe(false)
    expect(selectors.css).not.toBe('')
  })

  it('carries the aria pair when the element has one', () => {
    const el = fake({ tag: 'button', attrs: { role: 'tab', 'aria-label': 'Plans' } })
    expect(buildSelectors(asElement(el), { isUnique: () => true }).aria).toEqual({
      role: 'tab',
      name: 'Plans',
    })
  })
})

describe('nthOfType', () => {
  it('counts only same-tag siblings', () => {
    const root = fake({ tag: 'div', children: [{ tag: 'span' }, { tag: 'p' }, { tag: 'p' }] })
    expect(nthOfType(asElement(root.children[2]))).toBe(2)
  })
})
