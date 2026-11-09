import { boxOf, siblingGroup } from './elementWalk'
import { collectMatchedRules } from './matchedRules'
import { buildSelectors } from './selectorPath'
import type { MatchedRulesResult } from './matchedRules'
import type {
  AncestorSummary,
  TargetCapture,
  TargetIdentity,
  TargetText,
} from '../types/target'

/**
 * One picked element, as the packet sees it.
 *
 * D3 (the extension over-captures on purpose): the extension iterates on Chrome Web Store
 * review timescales and the backend iterates hourly, so a field we did not capture is a
 * field missing from every packet already logged, forever. Everything cheap is captured.
 * Everything capped SAYS it was capped.
 */

export const CAPS = {
  ownText: 400,
  fullText: 2000,
  attributes: 40,
  attributeValue: 300,
  classes: 24,
  ancestors: 8,
}

/**
 * The computed properties worth carrying. Not `getComputedStyle`'s full ~340 — that is
 * 30KB per element of mostly UA defaults, and the packet is submitted over the wire.
 * The list covers everything the stepper can change plus the context needed to read it.
 */
export const CAPTURED_PROPERTIES = [
  'display', 'position', 'box-sizing', 'flex-direction', 'align-items', 'justify-content',
  'gap', 'row-gap', 'column-gap',
  'padding-top', 'padding-right', 'padding-bottom', 'padding-left',
  'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
  'width', 'height', 'max-width', 'min-height',
  'font-family', 'font-size', 'font-weight', 'line-height', 'letter-spacing', 'text-align',
  'text-transform', 'color', 'background-color', 'opacity',
  'border-radius', 'border-top-width', 'border-top-color', 'border-top-style',
  'box-shadow', 'overflow', 'z-index',
]

export interface TextCapture extends TargetText {
  truncated_count: number
}

/**
 * The ONE normalization every text comparison uses — collapse whitespace, trim, lowercase.
 * Exported because `duplicateScan.ts` matches page-wide duplicates against `text.normalized`,
 * and two spellings of "normalized" would make "this text appears twice" quietly wrong.
 */
export function normalizeText(value: string): string {
  return value.replace(/\s+/g, ' ').trim().toLowerCase()
}

function truncate(value: string, cap: number): { value: string; dropped: number } {
  if (value.length <= cap) return { value, dropped: 0 }
  return { value: value.slice(0, cap), dropped: value.length - cap }
}

/**
 * `own` is the element's OWN text nodes only; `full` includes descendants. The distinction
 * decides Text intent: an element with children whose own text is empty is a container, and
 * offering to "edit the string" of a container edits nothing.
 */
export function collectText(el: Element): TextCapture {
  let own = ''
  for (const node of Array.from(el.childNodes)) {
    if (node.nodeType === 3) own += node.nodeValue ?? ''
  }
  const ownCut = truncate(own.trim(), CAPS.ownText)
  const fullCut = truncate((el.textContent ?? '').trim(), CAPS.fullText)
  return {
    own: ownCut.value,
    full: fullCut.value,
    normalized: normalizeText(fullCut.value),
    truncated: ownCut.dropped > 0 || fullCut.dropped > 0,
    truncated_count: ownCut.dropped + fullCut.dropped,
  }
}

export function collectIdentity(el: Element): TargetIdentity {
  const attributes: Record<string, string> = {}
  const names = Array.from(el.attributes ?? []).slice(0, CAPS.attributes)
  for (const attr of names) {
    attributes[attr.name] = truncate(attr.value, CAPS.attributeValue).value
  }
  const raw = typeof el.className === 'string' ? el.className : (el.getAttribute('class') ?? '')
  return {
    tag: el.tagName.toLowerCase(),
    id: el.getAttribute('id') ?? '',
    classes: raw.split(/\s+/).filter((c) => c.length > 0).slice(0, CAPS.classes),
    attributes,
  }
}

export function collectAncestors(el: Element): AncestorSummary[] {
  const out: AncestorSummary[] = []
  let cur = el.parentElement
  while (cur !== null && out.length < CAPS.ancestors) {
    const data: Record<string, string> = {}
    for (const attr of Array.from(cur.attributes ?? [])) {
      if (attr.name.startsWith('data-')) data[attr.name] = truncate(attr.value, CAPS.attributeValue).value
    }
    const raw = typeof cur.className === 'string' ? cur.className : (cur.getAttribute('class') ?? '')
    out.push({
      tag: cur.tagName.toLowerCase(),
      classes: raw.split(/\s+/).filter((c) => c.length > 0).slice(0, CAPS.classes),
      data,
    })
    cur = cur.parentElement
  }
  return out
}

export function collectComputed(el: Element, view: Window = window): Record<string, string> {
  const style = view.getComputedStyle(el)
  const out: Record<string, string> = {}
  for (const property of CAPTURED_PROPERTIES) {
    const value = style.getPropertyValue(property)
    if (value !== '') out[property] = value
  }
  return out
}

/** Everything the caps dropped, carried on the entry intent (the packet's open payload). */
export interface CaptureCaps {
  text_truncated_count: number
  matched_rules_truncated_count: number
}

export interface CaptureResult {
  capture: TargetCapture
  caps: CaptureCaps
  matched: MatchedRulesResult
}

export function captureTarget(el: Element, view: Window = window): CaptureResult {
  const doc = el.ownerDocument ?? view.document
  const text = collectText(el)
  const matched = collectMatchedRules(el, doc)
  const box = boxOf(el)
  const group = siblingGroup(el)
  const capture: TargetCapture = {
    selectors: buildSelectors(el, {
      isUnique: (selector) => {
        try {
          return doc.querySelectorAll(selector).length === 1
        } catch {
          return false
        }
      },
    }),
    identity: collectIdentity(el),
    text: { own: text.own, full: text.full, normalized: text.normalized, truncated: text.truncated },
    geometry: {
      rect: { x: box.left, y: box.top, w: box.width, h: box.height },
      scroll: { x: view.scrollX, y: view.scrollY },
      in_viewport: box.bottom > 0 && box.top < view.innerHeight && box.right > 0 && box.left < view.innerWidth,
    },
    computed: collectComputed(el, view),
    matched_rules: matched.rules,
    ancestors: collectAncestors(el),
    siblings: { index: group.index, count: group.count, same_shape: group.same_shape },
  }
  return {
    capture,
    matched,
    caps: {
      text_truncated_count: text.truncated_count,
      matched_rules_truncated_count: matched.truncated_count,
    },
  }
}
