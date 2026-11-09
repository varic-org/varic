import { describe, expect, it } from 'vitest'
import { CAPS, collectAncestors, collectIdentity, collectText } from '../targetCapture'
import { asElement, fake, flatten } from '../fakeDom'

describe('collectText', () => {
  it('separates the element OWN text from its descendants — the Text intent depends on it', () => {
    const card = fake({
      tag: 'div',
      children: [{ tag: 'h3', text: 'Team' }, { tag: 'p', text: 'For growing teams' }],
    })
    const text = collectText(asElement(card))
    expect(text.own).toBe('')
    expect(text.full).toBe('TeamFor growing teams')
  })

  it('keeps the own text of a leaf', () => {
    const button = fake({ tag: 'button', text: '  Get started  ' })
    expect(collectText(asElement(button)).own).toBe('Get started')
  })

  it('normalizes for matching without destroying the original', () => {
    const el = fake({ tag: 'p', text: '  Start   FREE\ntoday ' })
    const text = collectText(asElement(el))
    expect(text.normalized).toBe('start free today')
    expect(text.full).toBe('Start   FREE\ntoday')
  })

  it('SAYS when it truncated, and by how much', () => {
    const long = 'x'.repeat(CAPS.fullText + 500)
    const text = collectText(asElement(fake({ tag: 'p', text: long })))
    expect(text.full).toHaveLength(CAPS.fullText)
    expect(text.truncated).toBe(true)
    expect(text.truncated_count).toBeGreaterThan(0)
  })

  it('does not claim truncation when nothing was dropped', () => {
    expect(collectText(asElement(fake({ tag: 'p', text: 'short' }))).truncated).toBe(false)
  })
})

describe('collectIdentity', () => {
  it('captures every attribute, which is where an image src and alt live', () => {
    const img = fake({ tag: 'img', attrs: { src: '/hero.png', alt: 'A hero', loading: 'lazy' } })
    const identity = collectIdentity(asElement(img))
    expect(identity.tag).toBe('img')
    expect(identity.attributes).toMatchObject({ src: '/hero.png', alt: 'A hero', loading: 'lazy' })
  })

  it('caps a pathological attribute value rather than shipping it whole', () => {
    const el = fake({ tag: 'div', attrs: { 'data-state': 'y'.repeat(CAPS.attributeValue + 200) } })
    expect(collectIdentity(asElement(el)).attributes['data-state']).toHaveLength(CAPS.attributeValue)
  })

  it('reports an absent id as empty, not as a missing key', () => {
    expect(collectIdentity(asElement(fake({ tag: 'div' }))).id).toBe('')
  })
})

describe('collectAncestors', () => {
  it('summarises the chain and keeps only data-* attributes', () => {
    const root = fake({
      tag: 'main',
      attrs: { 'data-page': 'pricing', role: 'main' },
      children: [{ tag: 'section', classes: ['plans'], children: [{ tag: 'div', classes: ['plan'] }] }],
    })
    const leaf = flatten(root)[2]
    const chain = collectAncestors(asElement(leaf))
    expect(chain.map((a) => a.tag)).toEqual(['section', 'main'])
    expect(chain[1].data).toEqual({ 'data-page': 'pricing' })
    expect(chain[0].classes).toEqual(['plans'])
  })

  it('stops at the cap on a deeply nested tree', () => {
    let spec: Parameters<typeof fake>[0] = { tag: 'span' }
    for (let i = 0; i < CAPS.ancestors + 5; i++) spec = { tag: 'div', children: [spec] }
    const deepest = flatten(fake(spec)).find((el) => el.tagName === 'SPAN')
    if (deepest === undefined) throw new Error('fixture broken')
    expect(collectAncestors(asElement(deepest))).toHaveLength(CAPS.ancestors)
  })
})
