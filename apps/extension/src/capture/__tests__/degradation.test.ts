import { describe, expect, it } from 'vitest'
import { asElement, fake } from '../fakeDom'
import { classifyDegradation, closedShadow, foreignFrame, noDom, stylesHidden } from '../degradation'
import type { MatchedRulesResult } from '../matchedRules'

const clean: MatchedRulesResult = {
  rules: [{ sheet: '<inline>', readable: true, selector: '.a', specificity: [0, 1, 0], declarations: {} }],
  truncated: false,
  truncated_count: 0,
}
const blocked: MatchedRulesResult = {
  rules: [{ sheet: 'https://cdn.stripe.com/app.css', readable: false, reason: 'cross_origin' }],
  truncated: false,
  truncated_count: 0,
}

describe('classifyDegradation', () => {
  it('is null for an ordinary element — the good path is not a degradation', () => {
    expect(
      classifyDegradation({ element: asElement(fake({ tag: 'button' })), matched: clean, ownText: 'Buy' }),
    ).toBeNull()
  })

  it('reports a canvas with the spec copy, verbatim', () => {
    const result = classifyDegradation({
      element: asElement(fake({ tag: 'canvas' })),
      matched: clean,
      ownText: '',
    })
    expect(result?.kind).toBe('NO_DOM')
    expect(result?.chip).toBe('NO DOM')
    expect(result?.body).toBe(
      'This is drawn on a canvas. There are no elements inside it to point at — nothing to ' +
        'read, nothing to match against the repo.',
    )
    expect(result?.primary).toBe('Draw a region')
  })

  it('treats an <img> as pickable — its src and alt ARE evidence', () => {
    expect(
      classifyDegradation({
        element: asElement(fake({ tag: 'img', attrs: { src: '/hero.png', alt: 'Hero' } })),
        matched: clean,
        ownText: '',
      }),
    ).toBeNull()
  })

  it('treats an svg with real children as pickable, and an empty one as a picture', () => {
    const icon = fake({ tag: 'svg', children: [{ tag: 'path' }] })
    expect(classifyDegradation({ element: asElement(icon), matched: clean, ownText: '' })?.kind).toBe('NO_DOM')
    const chart = fake({ tag: 'svg', children: [{ tag: 'g' }, { tag: 'g' }, { tag: 'text' }] })
    expect(classifyDegradation({ element: asElement(chart), matched: clean, ownText: '' })).toBeNull()
  })

  it('elides an iframe origin to its registrable domain', () => {
    const result = classifyDegradation({
      element: asElement(fake({ tag: 'iframe' })),
      matched: clean,
      ownText: '',
      frameOrigin: 'https://js.stripe.com',
    })
    expect(result?.chip).toBe('ANOTHER SITE')
    expect(result?.body).toContain('This is an iframe from stripe.com.')
  })

  it("offers the wrapper, not Cancel, for a closed shadow root", () => {
    const result = classifyDegradation({
      element: asElement(fake({ tag: 'div' })),
      matched: clean,
      ownText: '',
      closedShadowRoot: true,
    })
    expect(result?.kind).toBe('CLOSED')
    expect(result?.secondary).toBe('Pick the wrapper')
  })

  it('offers a text edit when the styles are hidden but the element has words', () => {
    const result = classifyDegradation({
      element: asElement(fake({ tag: 'h1' })),
      matched: blocked,
      ownText: 'Pricing',
    })
    expect(result?.chip).toBe('STYLES HIDDEN')
    expect(result?.body).toContain('the stylesheet from cdn.stripe.com')
    expect(result?.primary).toBe('Edit the text')
  })

  it('falls back to a region when there is no text to edit — an offer must be takeable', () => {
    const result = classifyDegradation({
      element: asElement(fake({ tag: 'div' })),
      matched: blocked,
      ownText: '',
    })
    expect(result?.primary).toBe('Draw a region')
  })

  it('reports the frame boundary first: it is the one the designer has to work around', () => {
    const result = classifyDegradation({
      element: asElement(fake({ tag: 'canvas' })),
      matched: blocked,
      ownText: '',
      frameOrigin: 'https://charts.example.co.uk',
    })
    expect(result?.kind).toBe('ANOTHER_SITE')
  })
})

describe('every degradation offers a rescue that is actually built', () => {
  /**
   * The popover's primary button ran ONE handler for every variant: a toast saying Region was
   * not built. So a designer clicking "Edit the text" was told about Region — wrong twice,
   * since it is not what they pressed and Region shipped in the wave after that toast was
   * written. R6 says every failure ends in something to press; a button that presses into a
   * message about a different feature is not that.
   */
  const ALL = [
    noDom(),
    closedShadow(),
    foreignFrame('https://other.example'),
    stylesHidden('fonts.googleapis.com', true),
    stylesHidden('fonts.googleapis.com', false),
  ]
  const BUILT = new Set(['Draw a region', 'Edit the text', 'Pick the wrapper', 'Cancel'])

  it('names only rescues the extension can actually perform', () => {
    for (const d of ALL) {
      expect(BUILT.has(d.primary), `primary "${d.primary}" is not a built rescue`).toBe(true)
      expect(BUILT.has(d.secondary), `secondary "${d.secondary}" is not built`).toBe(true)
    }
  })

  it('never says a mode is unbuilt — Pick, Measure and Region all exist', () => {
    for (const d of ALL) {
      expect(`${d.chip} ${d.body} ${d.primary} ${d.secondary}`).not.toMatch(/not built/i)
    }
  })
})
