import { SKIP_TAGS } from './regionScan'
import { boxOf, shapeSignature } from './elementWalk'
import { buildCss } from './selectorPath'
import { normalizeText } from './targetCapture'

/**
 * The page-wide duplicate signal (EVIDENCE_THROUGH_PLAN §6.3).
 *
 * `siblings` sees one parent only, so "Acme" appearing in the header AND the footer was
 * invisible to every packet — the resolver classed it ambiguous and skipped the mark. This
 * scan is a silent capture: at pick time, count every other element on the page that reads or
 * is shaped like the picked one, and record for each a one-line discriminator built from
 * STRUCTURAL FACTS ONLY (tag, ancestor landmarks, viewport position) — never a semantic
 * judgment, which would need the model call this module exists to avoid. It never interrupts
 * the designer; the result rides the pick entry's open intent payload as `intent.duplicates`.
 *
 * The walk is `regionScan`'s skeleton on purpose: `querySelectorAll('*')` with a hard cap,
 * the same SKIP set, the overlay host excluded, and `scan_incomplete` honesty when the page
 * is bigger than the cap — a short list must never read as the whole page.
 */

/** Same budget as the region walk, for the same reason: it runs on somebody else's page. */
export const DUPLICATE_SCAN_CAP = 6000

/** How many duplicates travel with their discriminator. The COUNT is always the true one. */
export const DUPLICATE_SAMPLE_CAP = 5

/** Own-text snippet cap on each sampled duplicate. */
export const DUPLICATE_TEXT_CAP = 60

const LANDMARKS = new Set(['nav', 'header', 'footer', 'main', 'aside', 'form', 'section', 'article'])

export interface DuplicateOther {
  /** Best-effort `buildCss` path — possibly ambiguous, never absent. */
  selector: string
  /** Structural facts: short ancestry plus where in the viewport. E.g. `nav > span, viewport top`. */
  where: string
  /** Own-text snippet, ≤ DUPLICATE_TEXT_CAP chars. */
  text: string
}

export interface DuplicateScanResult {
  /** How many OTHER elements matched, before the sample cap. 0 is a real, honest answer. */
  count: number
  /** True when `others` holds fewer than `count` — the sample cap bit. */
  truncated: boolean
  /** True when the walk stopped early — the count is a floor, not the whole page. */
  scan_incomplete: boolean
  others: DuplicateOther[]
}

export interface DuplicateScanOptions {
  doc?: Document
  /** Our own overlay host. Its subtree is never evidence about the customer's page. */
  exclude?: Element | null
  scanCap?: number
  sampleCap?: number
  /** Viewport height in CSS px, for the position fact. 0 leaves the position out. */
  viewportH?: number
}

/** The element's OWN text nodes, normalized exactly as `TargetText.normalized` is. */
export function normalizedOwnText(el: Element): string {
  let own = ''
  for (const node of Array.from(el.childNodes)) {
    if (node.nodeType === 3) own += node.nodeValue ?? ''
  }
  return normalizeText(own)
}

/**
 * `nav > span, viewport top` — the discriminator's facts, and only facts the walk has: the
 * tag, the nearest landmark (or plain parent) tag, and where the box sits relative to the
 * viewport. "The one in the top bar" is the designer's judgment to make; this line gives
 * them the coordinates to make it with.
 */
export function describeWhere(el: Element, viewportH: number): string {
  const tag = el.tagName.toLowerCase()
  let landmark: Element | null = null
  let cur = el.parentElement
  for (let guard = 0; cur !== null && guard < 12; guard++) {
    if (LANDMARKS.has(cur.tagName.toLowerCase())) {
      landmark = cur
      break
    }
    cur = cur.parentElement
  }
  const anchor = landmark ?? el.parentElement
  const ancestry = anchor === null ? tag : `${anchor.tagName.toLowerCase()} > ${tag}`
  if (viewportH <= 0) return ancestry
  const box = boxOf(el)
  const position =
    box.bottom <= 0
      ? 'above the viewport'
      : box.top >= viewportH
        ? 'below the viewport'
        : box.top < viewportH * 0.25
          ? 'viewport top'
          : 'in the viewport'
  return `${ancestry}, ${position}`
}

function snippetOf(el: Element): string {
  let own = ''
  for (const node of Array.from(el.childNodes)) {
    if (node.nodeType === 3) own += node.nodeValue ?? ''
  }
  return own.replace(/\s+/g, ' ').trim().slice(0, DUPLICATE_TEXT_CAP)
}

/**
 * Every OTHER element that duplicates the picked one.
 *
 * Match rule: same normalized own text when the picked element HAS own text; same
 * `shapeSignature` when it does not (an icon button duplicated across a toolbar has no text
 * to match on). Ancestors and descendants of the picked element are excluded — a heading's
 * wrapper "contains" the same text without being a second instance of anything.
 */
export function scanDuplicates(picked: Element, options: DuplicateScanOptions = {}): DuplicateScanResult {
  const doc = options.doc ?? picked.ownerDocument ?? document
  const scanCap = options.scanCap ?? DUPLICATE_SCAN_CAP
  const sampleCap = options.sampleCap ?? DUPLICATE_SAMPLE_CAP
  const exclude = options.exclude ?? null
  const viewportH = options.viewportH ?? doc.defaultView?.innerHeight ?? 0

  const ownText = normalizedOwnText(picked)
  const signature = ownText === '' ? shapeSignature(picked) : null

  const isUnique = (selector: string): boolean => {
    try {
      return doc.querySelectorAll(selector).length === 1
    } catch {
      return false
    }
  }

  const all = doc.querySelectorAll('*')
  const limit = Math.min(all.length, scanCap)
  let count = 0
  const others: DuplicateOther[] = []
  for (let i = 0; i < limit; i++) {
    const element = all[i]
    if (SKIP_TAGS.has(element.tagName)) continue
    if (exclude !== null && (element === exclude || exclude.contains(element))) continue
    // Self, ancestors and descendants are one instance, not duplicates of each other.
    if (element === picked || element.contains(picked) || picked.contains(element)) continue
    const matches =
      signature === null
        ? normalizedOwnText(element) === ownText
        : shapeSignature(element) === signature
    if (!matches) continue
    count++
    if (others.length < sampleCap) {
      others.push({
        selector: buildCss(element, { isUnique }),
        where: describeWhere(element, viewportH),
        text: snippetOf(element),
      })
    }
  }

  return {
    count,
    truncated: count > others.length,
    scan_incomplete: all.length > scanCap,
    others,
  }
}
