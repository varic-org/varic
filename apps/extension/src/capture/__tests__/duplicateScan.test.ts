import { describe, expect, it } from 'vitest'
import { DUPLICATE_SAMPLE_CAP, describeWhere, scanDuplicates } from '../duplicateScan'
import { asElement, fake, flatten } from '../fakeDom'
import type { FakeElement, FakeSpec } from '../fakeDom'

/**
 * The page-wide duplicate signal (§6.3): the evidence the resolver used to refuse over.
 * "Acme appears twice on this page" was invisible to every packet because `siblings`
 * sees one parent only; these tests pin that the scan finds the far-away twin, says where
 * it is in structural facts, and stays honest about every cap it hits.
 */

function pageDoc(root: FakeElement): Document {
  const all = flatten(root)
  return {
    // '*' is the walk; anything else is `buildCss`'s uniqueness probe, which this fake
    // deliberately answers "not unique" — no test may depend on a selector engine we wrote.
    querySelectorAll: (selector: string) => (selector === '*' ? all : []),
  } as unknown as Document
}

function page(children: FakeSpec[]): FakeElement {
  return fake({ tag: 'html', children: [{ tag: 'body', children }] })
}

function find(root: FakeElement, predicate: (el: FakeElement) => boolean): FakeElement {
  const hit = flatten(root).find(predicate)
  if (hit === undefined) throw new Error('fixture element not found')
  return hit
}

describe('scanDuplicates — by text', () => {
  const root = page([
    { tag: 'header', children: [{ tag: 'h1', text: 'Acme', rect: { x: 0, y: 10, w: 200, h: 40 } }] },
    { tag: 'main', children: [{ tag: 'p', text: 'Advocacy that listens' }] },
    { tag: 'footer', children: [{ tag: 'span', text: '  acme  ', rect: { x: 0, y: 2000, w: 80, h: 16 } }] },
  ])
  const picked = find(root, (el) => el.tagName === 'H1')

  it('finds the far-away element with the same normalized own text', () => {
    const scan = scanDuplicates(asElement(picked), { doc: pageDoc(root) })
    expect(scan.count).toBe(1)
    expect(scan.others).toHaveLength(1)
    expect(scan.others[0].text).toBe('acme')
    expect(scan.others[0].selector).toContain('span')
  })

  it('never counts the picked element itself', () => {
    const lonely = page([{ tag: 'h1', text: 'Unique heading' }])
    const el = find(lonely, (e) => e.tagName === 'H1')
    const scan = scanDuplicates(asElement(el), { doc: pageDoc(lonely) })
    expect(scan).toEqual({ count: 0, truncated: false, scan_incomplete: false, others: [] })
  })

  it('excludes ancestors and descendants — one instance, not duplicates of each other', () => {
    // The wrapper carries the same own text as the span inside it; neither direction of
    // containment is a second instance of anything.
    const tree = page([
      {
        tag: 'div',
        text: 'Twice',
        children: [{ tag: 'span', text: 'Twice', children: [{ tag: 'b', text: 'Twice' }] }],
      },
    ])
    const span = find(tree, (el) => el.tagName === 'SPAN')
    const scan = scanDuplicates(asElement(span), { doc: pageDoc(tree) })
    expect(scan.count).toBe(0)
  })

  it('matches on the normalization the packet already uses — case and whitespace fold', () => {
    const tree = page([
      { tag: 'h2', text: 'Get   Started' },
      { tag: 'a', text: 'get started' },
    ])
    const h2 = find(tree, (el) => el.tagName === 'H2')
    expect(scanDuplicates(asElement(h2), { doc: pageDoc(tree) }).count).toBe(1)
  })
})

describe('scanDuplicates — by shape when textless', () => {
  const root = page([
    { tag: 'nav', children: [{ tag: 'button', classes: ['icon', 'ghost'] }] },
    { tag: 'main', children: [{ tag: 'button', classes: ['ghost', 'icon'] }, { tag: 'button', classes: ['primary'] }] },
  ])
  const picked = find(root, (el) => el.tagName === 'BUTTON' && el.className === 'icon ghost')

  it('falls back to the shape signature — same tag, same class SET', () => {
    const scan = scanDuplicates(asElement(picked), { doc: pageDoc(root) })
    // The order-insensitive twin matches; button.primary does not.
    expect(scan.count).toBe(1)
    expect(scan.others[0].selector).toContain('button')
  })
})

describe('scanDuplicates — honesty about caps', () => {
  it('samples at most the cap, keeps the true count, and says it truncated', () => {
    const many: FakeSpec[] = Array.from({ length: DUPLICATE_SAMPLE_CAP + 4 }, () => ({
      tag: 'li',
      text: 'Repeated row',
    }))
    const root = page([{ tag: 'ul', children: [...many, { tag: 'li', text: 'Repeated row', attrs: { id: 'picked' } }] }])
    const picked = find(root, (el) => el.getAttribute('id') === 'picked')
    const scan = scanDuplicates(asElement(picked), { doc: pageDoc(root) })
    expect(scan.count).toBe(DUPLICATE_SAMPLE_CAP + 4)
    expect(scan.others).toHaveLength(DUPLICATE_SAMPLE_CAP)
    expect(scan.truncated).toBe(true)
  })

  it('says when the walk stopped early, so the count reads as a floor', () => {
    const many: FakeSpec[] = Array.from({ length: 30 }, (_, i) => ({ tag: 'p', text: `row ${i}` }))
    const root = page(many)
    const picked = find(root, (el) => el.tagName === 'P')
    const scan = scanDuplicates(asElement(picked), { doc: pageDoc(root), scanCap: 10 })
    expect(scan.scan_incomplete).toBe(true)
  })

  it('excludes our own overlay host — never evidence about the customer page', () => {
    const root = page([
      { tag: 'h1', text: 'Acme' },
      { tag: 'varic-host', children: [{ tag: 'span', text: 'Acme' }] },
    ])
    const picked = find(root, (el) => el.tagName === 'H1')
    const host = find(root, (el) => el.tagName === 'VARIC-HOST')
    expect(scanDuplicates(asElement(picked), { doc: pageDoc(root), exclude: asElement(host) }).count).toBe(0)
    expect(scanDuplicates(asElement(picked), { doc: pageDoc(root) }).count).toBe(1)
  })
})

describe('describeWhere — structural facts only', () => {
  const root = page([
    { tag: 'nav', children: [{ tag: 'span', text: 'Acme', rect: { x: 0, y: 8, w: 80, h: 16 } }] },
    { tag: 'footer', children: [{ tag: 'span', text: 'Acme', rect: { x: 0, y: 2400, w: 80, h: 16 } }] },
  ])

  it('names the landmark ancestor and the viewport position', () => {
    const inNav = find(root, (el) => el.tagName === 'SPAN' && el.parentElement?.tagName === 'NAV')
    expect(describeWhere(asElement(inNav), 900)).toBe('nav > span, viewport top')
  })

  it('says below the viewport for the footer twin', () => {
    const inFooter = find(root, (el) => el.parentElement?.tagName === 'FOOTER')
    expect(describeWhere(asElement(inFooter), 900)).toBe('footer > span, below the viewport')
  })

  it('leaves the position out rather than inventing one when the viewport is unknown', () => {
    const inNav = find(root, (el) => el.parentElement?.tagName === 'NAV')
    expect(describeWhere(asElement(inNav), 0)).toBe('nav > span')
  })
})
