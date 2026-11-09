import { BASE_TAG } from '../overlay/overlayHost'

/**
 * HOW the page notices a DevTools edit, so `autoCapture.ts` can decide when to sweep.
 *
 * The spike (`docs/CHROME_EXTENSION_SPIKE_RESULTS.md`) proved both kinds of edit are visible
 * to page scripts, but not the same way:
 *
 *  - **`element.style` edits rewrite the style ATTRIBUTE.** A MutationObserver on
 *    `attributeFilter: ['style']` sees them at zero polling cost. DELIBERATELY NOT `class`:
 *    the capture pipeline diffs stylesheets and inline styles only (`captureRun.ts`), so a
 *    class swap produces nothing capturable — watching it would buy false sweeps on every
 *    page whose own scripts toggle classes (carousels, spinners) and land nothing.
 *  - **Rule edits touch only the CSSOM and fire no event.** The only way to see them is to
 *    look, so `sheetCheckFor` builds a cheap fingerprint the poll compares.
 *
 * THE FINGERPRINT IS THE CHEAP HALF OF THE SWEEP, on the spike's own numbers: it reads
 * `cssText` per TOP-LEVEL rule (a grouping rule serializes its nested content, so a nested
 * edit changes the parent's text — no recursion, no per-declaration loop, spike B.5's V2/V3
 * shape). Cost still scales with declarations, so the poll is BUDGETED: over
 * `POLL_DECLARATION_BUDGET` the check is refused outright (`null`) and the page runs on the
 * mutation signal alone — §6.6's "fatal for anything polling" is about exactly the pages the
 * budget excludes. At the budget, one check costs a few ms every `POLL_MS`; a rule edit on an
 * over-budget page still lands with the next style-attribute signal or the deactivating press's flush.
 */

/**
 * linear.app's whole sheet set (16,499 declarations) fingerprints in the low milliseconds and
 * notion.com (40,760) measurably does not; the line sits between them, at the same order the
 * baseline's own DECLARATION_BUDGET (40k) calls "where this is going to be felt" — but drawn
 * lower, because the poll pays it every two seconds and the baseline pays it once.
 */
export const POLL_DECLARATION_BUDGET = 25000

/** FNV-1a over a string, folded into the running hash. Same spirit as ruleKey.hashDeclarations. */
function fold(hash: number, text: string): number {
  let h = hash
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h
}

/**
 * One number for the current state of every READABLE sheet. Unreadable sheets contribute
 * nothing — the capture cannot diff them either, so a change there is invisible to the whole
 * path and honestly reported by the capture verdict's caveats, not here.
 */
export function sheetFingerprint(doc: Document = document): number {
  let hash = 0x811c9dc5 | 0
  const sheets = Array.from(doc.styleSheets) as CSSStyleSheet[]
  for (const sheet of sheets) {
    if (sheet.disabled) continue
    let rules: CSSRuleList
    try {
      rules = sheet.cssRules
    } catch {
      continue // the 31% cross-origin path — invisible to capture too
    }
    for (let i = 0; i < rules.length; i++) hash = fold(hash, rules[i].cssText)
  }
  return hash
}

/**
 * The poll's question, primed at recording start: "did the sheets move since I last asked?"
 * Stateful on purpose — each yes advances the reference, so a burst of edits answers yes once
 * per poll tick and the debounce coalesces the rest.
 *
 * `null` refuses the poll for a page whose declaration count makes even the cheap read a
 * periodic jank (`declarationCount` comes from the baseline the recording just took, so the
 * answer costs nothing extra).
 */
export function sheetCheckFor(
  declarationCount: number,
  doc: Document = document,
): (() => boolean) | null {
  if (declarationCount > POLL_DECLARATION_BUDGET) return null
  let last = sheetFingerprint(doc)
  return () => {
    const next = sheetFingerprint(doc)
    if (next === last) return false
    last = next
    return true
  }
}

/**
 * Our own overlay is the one thing on the page that must never look like a designer's edit:
 * the screenshot path writes an attribute on the host element around every shot (`data-shot`,
 * the curtain — it was the `style` attribute until 2026-10-13), and an observer that took
 * that for an edit would turn each capture's own shot into the signal for the next capture —
 * a self-sustaining sweep loop. `attributeFilter: ['style']` no longer even sees it; this
 * check stays so that neither a wider filter nor a host style write can bring it back. The host is the only extension
 * element in the light DOM (everything else lives inside its closed shadow root, which a
 * document-level observer cannot see), and its tag is minted from BASE_TAG.
 */
export function isOverlayElement(el: { tagName?: unknown }): boolean {
  return typeof el.tagName === 'string' && el.tagName.toLowerCase().startsWith(BASE_TAG)
}

/** Pure: does this batch of records contain a mutation worth a signal? */
export function relevantRecord(
  records: ReadonlyArray<{ target: unknown }>,
  ignore: (el: { tagName?: unknown }) => boolean = isOverlayElement,
): boolean {
  return records.some((record) => {
    const target = record.target as { tagName?: unknown } | null
    return target !== null && typeof target === 'object' && !ignore(target)
  })
}

export interface ObserveOptions {
  doc?: Document
  ignore?(el: { tagName?: unknown }): boolean
  /** Injectable because vitest runs in node, where MutationObserver does not exist. */
  observer?: typeof MutationObserver
}

/** Watch style-attribute rewrites document-wide. Returns the teardown. */
export function observeStyleAttributes(options: ObserveOptions, signal: () => void): () => void {
  const doc = options.doc ?? document
  const ignore = options.ignore ?? isOverlayElement
  const Ctor = options.observer ?? MutationObserver
  const observer = new Ctor((records) => {
    if (relevantRecord(records, ignore)) signal()
  })
  observer.observe(doc.documentElement, {
    attributes: true,
    subtree: true,
    attributeFilter: ['style'],
  })
  return () => observer.disconnect()
}
