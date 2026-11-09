import { captureTarget } from '../capture/targetCapture'
import type { CaptureResult } from '../capture/targetCapture'

/**
 * §6.2's second job. The stylesheet diff gives the AUTHORED change — `.plan { padding: 21px
 * 19px -> 28px 22px }` — which is what goes in the pull request. It does not say what that
 * touched. A `querySelectorAll` on the changed selector does: the blast radius, and the actual
 * elements.
 *
 * §6.3: each affected element becomes a FULL TargetPacket via the same `captureTarget` every
 * other mode uses, interned into the packet's top-level target map and referenced by id. Not a
 * second element representation — an element both hand-picked and DevTools-affected has to come
 * out of the packet as ONE object or the resolver gets two half-answers about the same node.
 *
 * COST (§6.6, measured): this is the only place Capture touches the DOM broadly, and it is
 * selector-driven — we query the handful of selectors that changed, never the whole tree. There
 * is no full-tree `getComputedStyle` sweep anywhere in this feature, and there must not be one:
 * that is 150ms-3s of blocked main thread.
 */

/**
 * Elements captured per changed selector. Capturing 400 Tailwind matches would put ~400 full
 * target packets on the wire for one padding edit; the COUNT is the signal that matters (§6.5)
 * and the packet says how many it dropped.
 */
export const BLAST_ELEMENT_CAP = 8

export interface BlastRadius {
  /** Everything the selector matches on this page right now. The number §6.5 asks for. */
  matched_count: number
  captures: CaptureResult[]
  truncated: boolean
  dropped: number
  /** True when the selector could not be run at all — an `:is()`/`:has()` form, or garbage. */
  unqueryable: boolean
}

export interface BlastOptions {
  doc?: Document
  view?: Window
  cap?: number
  /** Our own overlay host. Its subtree is never evidence about the customer's page. */
  exclude?: Element | null
}

export function blastRadiusOf(selectorText: string, options: BlastOptions = {}): BlastRadius {
  const doc = options.doc ?? document
  const view = options.view ?? window
  const cap = options.cap ?? BLAST_ELEMENT_CAP
  const exclude = options.exclude ?? null

  const branches = selectorBranches(selectorText)
  const elements: Element[] = []
  const seen = new Set<Element>()
  let queried = 0
  for (const branch of branches) {
    let found: Element[]
    try {
      found = Array.from(doc.querySelectorAll(branch))
    } catch {
      // A selector this Chrome cannot parse. Skipped, and the fact that NO branch ran is
      // reported below: "we could not look" and "nothing matched" are different facts and the
      // packet has to be able to tell them apart.
      continue
    }
    queried++
    for (const element of found) {
      if (seen.has(element)) continue
      if (exclude !== null && (element === exclude || exclude.contains(element))) continue
      seen.add(element)
      elements.push(element)
    }
  }
  if (queried === 0) {
    return { matched_count: 0, captures: [], truncated: false, dropped: 0, unqueryable: true }
  }
  const kept = elements.slice(0, cap)
  return {
    matched_count: elements.length,
    captures: kept.map((element) => captureTarget(element, view)),
    truncated: elements.length > kept.length,
    dropped: elements.length - kept.length,
    unqueryable: false,
  }
}

/**
 * A rule's selector list may be `.a, .b`. Each branch is queried separately and the UNION is
 * the blast radius — reporting `.a`'s count for a change that reached `.b` too is a wrong
 * number with a confident shape.
 */
export function selectorBranches(selectorText: string): string[] {
  return selectorText
    .split(',')
    .map((branch) => branch.trim())
    .filter((branch) => branch !== '')
}
