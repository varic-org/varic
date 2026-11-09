import { hashDeclarations } from './ruleKey'
import { readDeclarations } from './sheetSnapshot'

/**
 * The inline half of the Start baseline — every element's `style` attribute.
 *
 * This half is genuinely free, and that is measured, not assumed: 0.3–6ms on every site in the
 * nine-site set, throttled or not, against 300ms for the stylesheet half on github.com at 4x.
 * §6.6 bundles the two together as "nearly free"; the ratio between them is 200:1 and only one
 * of them deserves the phrase.
 *
 * THE WHITESPACE TRAP (spike 1b). DevTools does not write the attribute back the way the page
 * author wrote it — it writes `"\n    padding: 30px;\n"`. So the raw attribute is kept ONLY as
 * a cheap "might have changed" screen; the answer to "did it change" always comes from the
 * parsed declarations, which come from `element.style`, which is a real `CSSStyleDeclaration`.
 * String-diffing `cssText` here reports every reformat as an edit.
 */

export interface InlineSnapshot {
  /** Index into the element order the snapshot walked. Stable within one sweep. */
  index: number
  element: Element
  /** The `style` attribute exactly as it sits in the DOM. A HINT, never the verdict. */
  raw: string
  declarations: Record<string, string>
  hash: number
}

export interface InlineSweep {
  /**
   * Keyed by the ELEMENT, not by its index in the walk. The page's own JavaScript inserts and
   * removes nodes while the designer is in DevTools, and an index-keyed map turns one insertion
   * near the top of the body into "every inline style on the page changed". An element
   * reference survives that; it is the only identity here that does.
   */
  entries: Map<Element, InlineSnapshot>
  element_count: number
}

interface StyledElement extends Element {
  style?: CSSStyleDeclaration
}

/**
 * Only elements that HAVE a style attribute are recorded. A page with 4,489 elements and 12
 * inline styles keeps 12 records, and an element that gains an inline style between Start and
 * Capture is an addition rather than a change — which is exactly what it is.
 */
export function snapshotInline(doc: Document = document): InlineSweep {
  const all = doc.querySelectorAll('*')
  const entries = new Map<Element, InlineSnapshot>()
  for (let i = 0; i < all.length; i++) {
    const element = all[i] as StyledElement
    const raw = element.getAttribute('style')
    if (raw === null) continue
    const declarations = element.style === undefined ? {} : readDeclarations(element.style)
    entries.set(element, {
      index: i,
      element,
      raw,
      declarations,
      hash: hashDeclarations(declarations),
    })
  }
  return { entries, element_count: all.length }
}
