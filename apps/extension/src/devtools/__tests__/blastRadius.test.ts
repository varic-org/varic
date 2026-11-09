import { BLAST_ELEMENT_CAP, blastRadiusOf, selectorBranches } from '../blastRadius'
import { asElement, fake } from '../../capture/fakeDom'
import { describe, expect, it } from 'vitest'
import { fakeStyle } from '../fakeCssom'

/**
 * The DOM here is a stub with a fixed answer per selector: this file is about what our code
 * does with a match set, and testing Chrome's selector engine is testing Chrome.
 */
function stubDom(matches: Record<string, Element[]>) {
  const doc = {
    querySelectorAll: (selector: string) => {
      if (selector.startsWith('!')) throw new Error('SyntaxError')
      return matches[selector] ?? []
    },
    styleSheets: [],
  } as unknown as Document
  const view = {
    document: doc,
    getComputedStyle: () => fakeStyle({}),
    scrollX: 0,
    scrollY: 0,
    innerWidth: 1200,
    innerHeight: 800,
  } as unknown as Window
  return { doc, view }
}

const el = (id: string) => asElement(fake({ tag: 'div', attrs: { id }, classes: ['plan'] }))

describe('blast radius — §6.2 second job', () => {
  it('reports how many elements the changed selector actually matches', () => {
    const { doc, view } = stubDom({ '.plan': [el('a'), el('b'), el('c')] })
    const blast = blastRadiusOf('.plan', { doc, view })
    expect(blast.matched_count).toBe(3)
    expect(blast.captures).toHaveLength(3)
  })

  it('captures each affected element as a FULL target packet, not a selector string', () => {
    const { doc, view } = stubDom({ '.plan': [el('a')] })
    const capture = blastRadiusOf('.plan', { doc, view }).captures[0].capture
    expect(capture.identity.id).toBe('a')
    expect(capture.geometry.rect).toBeDefined()
    expect(capture.siblings).toBeDefined()
  })

  it('caps the elements it carries but never the count it reports', () => {
    // 400 Tailwind matches must not put 400 target packets on the wire for one padding edit.
    // The COUNT is the signal (§6.5); the packets are the illustration.
    const many = Array.from({ length: 400 }, (_, i) => el(`e${i}`))
    const { doc, view } = stubDom({ '.p-5': many })
    const blast = blastRadiusOf('.p-5', { doc, view })
    expect(blast.matched_count).toBe(400)
    expect(blast.captures).toHaveLength(BLAST_ELEMENT_CAP)
    expect(blast.truncated).toBe(true)
    expect(blast.dropped).toBe(400 - BLAST_ELEMENT_CAP)
  })

  it('unions the branches of a selector list instead of reporting the first one', () => {
    const shared = el('shared')
    const { doc, view } = stubDom({ '.a': [el('x'), shared], '.b': [shared, el('y')] })
    const blast = blastRadiusOf('.a, .b', { doc, view })
    expect(blast.matched_count).toBe(3)
  })

  it('says it could not look, rather than reporting zero matches', () => {
    // "We could not run this selector" and "nothing matched" are different facts and a
    // resolver that cannot tell them apart will confidently do the wrong thing.
    const { doc, view } = stubDom({})
    const blast = blastRadiusOf('!broken', { doc, view })
    expect(blast.unqueryable).toBe(true)
    expect(blast.matched_count).toBe(0)
  })

  it('reports zero matches as zero when the selector DID run', () => {
    const { doc, view } = stubDom({})
    expect(blastRadiusOf('.gone', { doc, view }).unqueryable).toBe(false)
  })

  it('never counts our own overlay as evidence about the customer page', () => {
    const ours = el('overlay')
    const { doc, view } = stubDom({ '.plan': [ours, el('real')] })
    const blast = blastRadiusOf('.plan', { doc, view, exclude: ours })
    expect(blast.matched_count).toBe(1)
  })
})

describe('selector branches', () => {
  it('splits and trims a selector list', () => {
    expect(selectorBranches('.a, .b > .c ,  .d')).toEqual(['.a', '.b > .c', '.d'])
  })

  it('drops empty branches from a trailing comma', () => {
    expect(selectorBranches('.a,')).toEqual(['.a'])
  })
})
