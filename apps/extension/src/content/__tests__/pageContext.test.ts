import { describe, expect, it } from 'vitest'
import { collectPageContext } from '../pageContext'

/**
 * `page.path` is the ROUTE KEY, not a cosmetic label. `extension_ingest.split_routes` groups
 * a packet's entries by it — one route per page — and every downstream surface reads that
 * grouping: the 202's `routes[]`, the resolver's per-page loop, and the `MARKED ON:` line the
 * coding agent is handed.
 *
 * `url.pathname` DROPS THE FRAGMENT. On a hash-routed SPA — `#/pricing`, `#/demo`, the older
 * Angular/Vue convention — every route has pathname `/`, so marks made on three different
 * screens all reported the same page and collapsed into ONE route group. R196 says a mark
 * knows which page it was made on; for those apps it did not.
 */
function at(href: string): ReturnType<typeof collectPageContext> {
  return collectPageContext({
    location: { href },
    title: 'T',
    referrer: '',
    documentElement: { lang: 'en' },
  } as unknown as Document)
}

describe('the route key a mark is grouped by', () => {
  it('keeps a hash ROUTE, so two SPA screens are two routes', () => {
    expect(at('https://app.co/#/pricing').path).not.toBe(at('https://app.co/#/demo').path)
    expect(at('https://app.co/#/pricing').path).toContain('pricing')
  })

  it('ignores a plain ANCHOR, so one page does not split into many', () => {
    // `#pricing` is a jump link on one page; `#/pricing` is a route. The leading slash is
    // the only thing that tells them apart, and guessing wrong is bad in both directions:
    // treat every anchor as a route and one page becomes five, ignore every hash and a
    // whole class of app reports one page for its entire site.
    expect(at('https://app.co/plans#pricing').path).toBe(at('https://app.co/plans#faq').path)
    expect(at('https://app.co/plans#pricing').path).toBe('/plans')
  })

  it('is unchanged for an ordinary path', () => {
    expect(at('https://app.co/pricing').path).toBe('/pricing')
    expect(at('https://app.co/').path).toBe('/')
  })

  it('still carries the full href, hash included', () => {
    expect(at('https://app.co/#/demo').url).toBe('https://app.co/#/demo')
  })
})
