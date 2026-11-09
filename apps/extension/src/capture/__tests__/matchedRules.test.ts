import { describe, expect, it } from 'vitest'
import { asElement, fake } from '../fakeDom'
import { MAX_RULES, collectMatchedRules, specificity, stylesAreHidden, unreadableHost } from '../matchedRules'
import type { MatchedRulesResult } from '../matchedRules'

/**
 * A stylesheet stub whose `cssRules` can THROW, because that is the case the packet schema
 * exists for: 31% of real production sheets do exactly that (measured 2026-08-21).
 */
function sheet(href: string | null, rules: Array<{ selectorText: string; decl: Record<string, string> }> | 'blocked') {
  const style = (decl: Record<string, string>) => {
    const keys = Object.keys(decl)
    return {
      length: keys.length,
      item: (i: number) => keys[i],
      getPropertyValue: (k: string) => decl[k] ?? '',
    }
  }
  return {
    href,
    disabled: false,
    get cssRules() {
      if (rules === 'blocked') throw new DOMException('cross-origin', 'SecurityError')
      return rules.map((r) => ({ selectorText: r.selectorText, style: style(r.decl) }))
    },
  }
}

function doc(sheets: unknown[]): Document {
  return { styleSheets: sheets } as unknown as Document
}

describe('specificity', () => {
  it('counts ids, classes/attrs/pseudo-classes and types', () => {
    expect(specificity('#app')).toEqual([1, 0, 0])
    expect(specificity('.plan-card')).toEqual([0, 1, 0])
    expect(specificity('div.plan-card[data-x]')).toEqual([0, 2, 1])
    expect(specificity('a:hover')).toEqual([0, 1, 1])
  })

  it('does not count a class name that only appears inside an attribute value', () => {
    expect(specificity('[data-class=".not-a-class"]')).toEqual([0, 1, 0])
  })

  it('counts a pseudo-element as a type, not a class', () => {
    expect(specificity('p::before')).toEqual([0, 0, 2])
  })
})

describe('collectMatchedRules', () => {
  const el = asElement(fake({ tag: 'div', classes: ['plan-card'], attrs: { id: 'pro' } }))

  it('marks an unreadable sheet rather than reporting it as having no rules', () => {
    const result = collectMatchedRules(el, doc([sheet('https://cdn.example.com/app.css', 'blocked')]))
    expect(result.rules).toEqual([
      { sheet: 'https://cdn.example.com/app.css', readable: false, reason: 'cross_origin' },
    ])
  })

  it('keeps only the selector branches that actually matched', () => {
    const result = collectMatchedRules(
      el,
      doc([sheet(null, [{ selectorText: '.other, .plan-card, .third', decl: { padding: '28px 22px' } }])]),
    )
    expect(result.rules[0]).toMatchObject({ sheet: '<inline>', readable: true, selector: '.plan-card' })
  })

  it('expands shorthands so a per-side edit has something to diff against', () => {
    const result = collectMatchedRules(
      el,
      doc([sheet(null, [{ selectorText: '.plan-card', decl: { padding: '28px 22px' } }])]),
    )
    const rule = result.rules[0]
    if (rule.readable !== true) throw new Error('expected a readable rule')
    expect(rule.declarations['padding-left']).toBe('22px')
    expect(rule.declarations.padding).toBe('28px 22px')
  })

  it('reports a disabled sheet as unreadable for its own reason', () => {
    const blocked = { ...sheet(null, []), disabled: true }
    const result = collectMatchedRules(el, doc([blocked]))
    expect(result.rules[0]).toEqual({ sheet: '<inline>', readable: false, reason: 'disabled' })
  })

  it('caps the rule list and SAYS how many it dropped', () => {
    const many = Array.from({ length: MAX_RULES + 7 }, () => ({
      selectorText: '.plan-card',
      decl: { color: 'red' },
    }))
    const result = collectMatchedRules(el, doc([sheet(null, many)]))
    expect(result.rules).toHaveLength(MAX_RULES)
    expect(result.truncated).toBe(true)
    expect(result.truncated_count).toBe(7)
  })

  it('one bad sheet does not lose the good ones', () => {
    const result = collectMatchedRules(
      el,
      doc([
        sheet('https://fonts.example.com/x.css', 'blocked'),
        sheet(null, [{ selectorText: '#pro', decl: { gap: '16px' } }]),
      ]),
    )
    expect(result.rules).toHaveLength(2)
    expect(result.rules[1].readable).toBe(true)
  })
})

describe('stylesAreHidden', () => {
  const hidden: MatchedRulesResult = {
    rules: [{ sheet: 'https://cdn.stripe.com/a.css', readable: false, reason: 'cross_origin' }],
    truncated: false,
    truncated_count: 0,
  }

  it('is true only when EVERY sheet refused', () => {
    expect(stylesAreHidden(hidden)).toBe(true)
    expect(
      stylesAreHidden({
        ...hidden,
        rules: [...hidden.rules, { sheet: '<inline>', readable: true, selector: '.a', specificity: [0, 1, 0], declarations: {} }],
      }),
    ).toBe(false)
  })

  it('is false when nothing matched at all — that is a different fact', () => {
    expect(stylesAreHidden({ rules: [], truncated: false, truncated_count: 0 })).toBe(false)
  })

  it('names the host for the copy the designer reads', () => {
    expect(unreadableHost(hidden)).toBe('cdn.stripe.com')
  })
})
