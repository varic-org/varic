import { boxOf } from './elementWalk'
import { captureTarget } from './targetCapture'
import { rankIntersecting } from './regionGeometry'
import type { Candidate, Coverage } from './regionGeometry'
import type { Rect, TargetCapture } from '../types/target'

/**
 * Everything the rectangle crosses (plan §5.3).
 *
 * A region is never supposed to be evidence-free: a crop with no DOM behind it is a
 * screenshot in a Slack thread, which is the thing this product replaces. So the drag is only
 * half of a region — this is the other half.
 */

/** How many intersecting elements ride along on one region. Beyond this the entry says so. */
export const REGION_ELEMENT_CAP = 12

/**
 * How many elements we look at before giving up. A pathological page (a spreadsheet, a big
 * SVG icon set) can hold 50k nodes, and walking all of them on the main thread of somebody
 * else's page is a stall they did not ask for. When it bites, the result SAYS the scan was
 * incomplete rather than reporting a short list as if it were the whole truth.
 */
export const REGION_SCAN_CAP = 6000

/**
 * Tags that are never evidence: `html` and `body` intersect everything, the rest render
 * nothing. Exported because `duplicateScan.ts` reuses this walk skeleton — two copies of
 * this set would drift the moment one scan learns a new tag.
 */
export const SKIP_TAGS = new Set(['HTML', 'BODY', 'HEAD', 'SCRIPT', 'STYLE', 'LINK', 'META', 'NOSCRIPT'])

/** One scanned element WITH its coverage, so salience survives from scan to packet. */
export interface RankedElement extends Coverage {
  element: Element
}

export interface RegionScan {
  /** Best fit first (`rankIntersecting`) — the element the box wraps leads the list. */
  elements: RankedElement[]
  /** Intersecting elements found, before the cap. */
  found: number
  truncated: boolean
  dropped: number
  /** True when the walk stopped early — the list is a sample, not the whole page. */
  scanIncomplete: boolean
}

export interface ScanOptions {
  doc?: Document
  /** Our own overlay host. Its subtree is never evidence about the customer's page. */
  exclude?: Element | null
  cap?: number
  scanCap?: number
}

export function scanRegion(rect: Rect, options: ScanOptions = {}): RegionScan {
  const doc = options.doc ?? document
  const cap = options.cap ?? REGION_ELEMENT_CAP
  const scanCap = options.scanCap ?? REGION_SCAN_CAP
  const exclude = options.exclude ?? null

  const all = doc.querySelectorAll('*')
  const candidates: Array<Candidate<Element>> = []
  const limit = Math.min(all.length, scanCap)
  for (let i = 0; i < limit; i++) {
    const element = all[i]
    // `html` and `body` intersect every region on every page. They are true and useless, and
    // they would eat the cap that the elements the designer actually pointed at need.
    if (SKIP_TAGS.has(element.tagName)) continue
    if (exclude !== null && (element === exclude || exclude.contains(element))) continue
    const box = boxOf(element)
    candidates.push({ item: element, rect: { x: box.left, y: box.top, w: box.width, h: box.height } })
  }

  const ranked = rankIntersecting(rect, candidates, cap)
  return {
    elements: ranked.hits.map((hit) => ({
      element: hit.item,
      boxCoverage: hit.boxCoverage,
      selfCoverage: hit.selfCoverage,
    })),
    found: ranked.total,
    truncated: ranked.truncated,
    dropped: ranked.dropped,
    scanIncomplete: all.length > scanCap,
  }
}

/**
 * One ranked element as the ENTRY intent will carry it (open payload, snake_case — the
 * backend's `extension_objective` reads these names). The label repeats `describeElements`'
 * vocabulary so a human diffing packet against popover sees the same handles.
 */
export interface RankedTargetEntry {
  label: string
  box_coverage: number
  self_coverage: number
}

export interface RankedCapture {
  targets: TargetCapture[]
  elementsRanked: RankedTargetEntry[]
  failed: number
}

/**
 * Capture each scanned element, keeping targets and coverage in LOCKSTEP:
 * `elementsRanked[i]` describes `targets[i]`, best fit first — which is what lets the
 * objective renderer say "the box wraps THIS one" instead of listing three elements flat
 * (the flat list is how a note about a button once repainted the page container). A
 * capture failure costs that element from BOTH lists, never the mark.
 */
export function captureRankedTargets(
  elements: RankedElement[],
  // Injectable for tests only — the default is the real capture, and `window` does not
  // exist in the node test environment.
  capture: (element: Element) => TargetCapture = (element) => captureTarget(element).capture,
): RankedCapture {
  const targets: TargetCapture[] = []
  const elementsRanked: RankedTargetEntry[] = []
  let failed = 0
  for (const ranked of elements) {
    try {
      const captured = capture(ranked.element)
      targets.push(captured)
      elementsRanked.push({
        label: describeElements([ranked.element])[0],
        box_coverage: ranked.boxCoverage,
        self_coverage: ranked.selfCoverage,
      })
    } catch {
      failed++
    }
  }
  return { targets, elementsRanked, failed }
}

/** The one-line summary the popover shows: `section.usage, h3, canvas#usage-chart`. */
export function describeElements(elements: Element[]): string[] {
  return elements.map((element) => {
    const id = element.getAttribute('id')
    if (id !== null && id !== '') return `${element.tagName.toLowerCase()}#${id}`
    const raw = typeof element.className === 'string' ? element.className : ''
    const first = raw.split(/\s+/).filter((c) => c.length > 0)[0]
    return first === undefined ? element.tagName.toLowerCase() : `${element.tagName.toLowerCase()}.${first}`
  })
}
