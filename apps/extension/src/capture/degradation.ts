import { stylesAreHidden, unreadableHost } from './matchedRules'
import type { MatchedRulesResult } from './matchedRules'

/**
 * Honest degradation. R6: every failure ends in something to press.
 *
 * Copy is CHROME_EXTENSION_CAPTURE_SPEC §8 verbatim. It is data, not markup, so a test can
 * assert the exact sentence a designer reads — copy that drifts from the spec is the kind of
 * change nobody notices in a diff.
 *
 * There is deliberately NO "capture it anyway" button on any of these. Shipping a packet the
 * extension already knows is useless is worse than refusing: the resolver cannot tell it
 * apart from a good one, and the designer finds out in a pull request.
 */

export type DegradationKind = 'NO_DOM' | 'CLOSED' | 'ANOTHER_SITE' | 'STYLES_HIDDEN'

export interface Degradation {
  kind: DegradationKind
  /** The grey chip's label. Grey means "I could not do the good thing here". */
  chip: string
  body: string
  primary: string
  secondary: string
}

// Exactly the spec's list. `<img>` is deliberately NOT here: it is pickable, and its src/alt
// are captured in identity.attributes — a picture with attributes is evidence, a canvas is not.
const NO_DOM_TAGS = ['canvas', 'video']

/** An `<svg>` with real children is a diagram we can point inside; an empty one is a picture. */
function svgIsOpaque(el: Element): boolean {
  if (el.tagName.toLowerCase() !== 'svg') return false
  const meaningful = Array.from(el.children).filter(
    (child) => !['title', 'desc', 'defs', 'metadata'].includes(child.tagName.toLowerCase()),
  )
  return meaningful.length <= 1
}

function registrableDomain(origin: string): string {
  try {
    const host = new URL(origin).host
    const parts = host.split('.')
    return parts.length <= 2 ? host : parts.slice(-2).join('.')
  } catch {
    return origin
  }
}

export function noDom(): Degradation {
  return {
    kind: 'NO_DOM',
    chip: 'NO DOM',
    body:
      'This is drawn on a canvas. There are no elements inside it to point at — nothing to ' +
      'read, nothing to match against the repo.',
    primary: 'Draw a region',
    secondary: 'Cancel',
  }
}

export function closedShadow(): Degradation {
  return {
    kind: 'CLOSED',
    chip: 'CLOSED',
    body:
      "This component hides what's inside it (a closed shadow root). I can see the wrapper, " +
      'not the parts.',
    primary: 'Draw a region',
    // Not Cancel: the wrapper IS pickable, so the second button is the other real action.
    secondary: 'Pick the wrapper',
  }
}

export function foreignFrame(origin: string): Degradation {
  return {
    kind: 'ANOTHER_SITE',
    chip: 'ANOTHER SITE',
    body: `This is an iframe from ${registrableDomain(origin)}. It's a different site, so its elements aren't ours to point at.`,
    primary: 'Draw a region',
    secondary: 'Cancel',
  }
}

export function stylesHidden(host: string, hasOwnText: boolean): Degradation {
  return {
    kind: 'STYLES_HIDDEN',
    chip: 'STYLES HIDDEN',
    body:
      `I can see this element, but not the CSS that styles it — the stylesheet from ${host} ` +
      "won't let us read it. Text edits still work; a spacing change would be a guess.",
    // Falls to a region when there is no text to edit — an offer the designer cannot take is
    // not an offer.
    primary: hasOwnText ? 'Edit the text' : 'Draw a region',
    secondary: 'Cancel',
  }
}

export interface ClassifyInput {
  element: Element
  matched: MatchedRulesResult
  ownText: string
  /** Set when the hit test landed on a cross-origin iframe. */
  frameOrigin?: string
  /** Set when the hit test could not enter a closed shadow root under the cursor. */
  closedShadowRoot?: boolean
}

/**
 * `null` means the pick is fine — the ordinary Text/Style popover opens.
 *
 * Order matters: a canvas inside a cross-origin iframe is reported as the iframe, because
 * that is the boundary the designer has to work around.
 */
export function classifyDegradation(input: ClassifyInput): Degradation | null {
  if (input.frameOrigin !== undefined) return foreignFrame(input.frameOrigin)
  if (input.closedShadowRoot === true) return closedShadow()
  const tag = input.element.tagName.toLowerCase()
  if (NO_DOM_TAGS.includes(tag) || svgIsOpaque(input.element)) return noDom()
  if (stylesAreHidden(input.matched)) {
    return stylesHidden(unreadableHost(input.matched), input.ownText !== '')
  }
  return null
}
