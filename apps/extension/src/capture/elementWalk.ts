import type { SiblingSummary } from '../types/target'

/**
 * Turning "the pixel under the cursor" into "the element the designer means".
 *
 * NOTE ON THE SPEC (CHROME_EXTENSION_CAPTURE_SPEC §4.1). It defines the walk as climbing to
 * "the first element that is not a pure layout wrapper — a wrapper being an element whose
 * rect equals its only child's rect". Read literally that REJECTS the element it is trying
 * to select: if a span fills its parent div, the div is the one whose rect equals its only
 * child's, so the literal rule skips past the div — the opposite of the stated intent
 * ("selects the element the designer sees, not the innermost span"). Implemented to the
 * intent: climb while the PARENT adds nothing visually, and stop at the outermost element
 * sharing the rect.
 */

export const MIN_TARGET_PX = 8
const RECT_TOLERANCE = 1

export interface Box {
  left: number
  top: number
  right: number
  bottom: number
  width: number
  height: number
}

export function boxOf(el: Element): Box {
  const r = el.getBoundingClientRect()
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height }
}

export function rectsMatch(a: Box, b: Box, tolerance = RECT_TOLERANCE): boolean {
  return (
    Math.abs(a.left - b.left) <= tolerance &&
    Math.abs(a.top - b.top) <= tolerance &&
    Math.abs(a.right - b.right) <= tolerance &&
    Math.abs(a.bottom - b.bottom) <= tolerance
  )
}

/** True when `parent` contributes no visible area of its own beyond `child`. */
export function isPureLayoutWrapper(parent: Element, child: Element): boolean {
  if (parent.children.length !== 1) return false
  if (parent.children[0] !== child) return false
  return rectsMatch(boxOf(parent), boxOf(child))
}

export function isTooSmall(el: Element): boolean {
  const box = boxOf(el)
  return box.width < MIN_TARGET_PX || box.height < MIN_TARGET_PX
}

export interface WalkOptions {
  /** Alt/Option held: take the literal hit-test result, no walk. */
  literal?: boolean
  /** Never climb past this element (the document element in production). */
  stopAt?: Element | null
}

/**
 * The candidate for a hover or a click.
 *
 * Two reasons to climb, in this order per step: the element is under 8x8 CSS px (unpickable
 * by hand), or its parent is a pure layout wrapper around it (visually the same box, so the
 * designer cannot have meant the inner one).
 */
export function resolveCandidate(start: Element, opts: WalkOptions = {}): Element {
  if (opts.literal === true) return start
  let cur = start
  for (let guard = 0; guard < 64; guard++) {
    const parent = cur.parentElement
    if (parent === null || parent === opts.stopAt) return cur
    if (isTooSmall(cur) || isPureLayoutWrapper(parent, cur)) {
      cur = parent
      continue
    }
    return cur
  }
  return cur
}

/**
 * The shape signature two siblings must share to count as "identical" for the scope
 * question. Tag plus the SET of classes: same component rendered N times produces the same
 * classes in the same order, and an order-insensitive comparison also survives a framework
 * that appends a state class to one of them.
 */
export function shapeSignature(el: Element): string {
  const raw = typeof el.className === 'string' ? el.className : (el.getAttribute('class') ?? '')
  const classes = raw.split(/\s+/).filter((c) => c.length > 0).sort()
  return `${el.tagName.toLowerCase()}|${classes.join('.')}`
}

export interface SiblingGroup extends SiblingSummary {
  /** The elements the scope question would apply to, in document order, self included. */
  elements: Element[]
}

/**
 * The elements a "change all N" would touch.
 *
 * `count` is the size of the SAME-SHAPE group, not of `parent.children` — the question the
 * designer is asked is "this one or all three identical ones", so the number in the copy has
 * to be the number of things that would change. A lone element reports count 1 and
 * `same_shape: false`, which is what suppresses the question entirely.
 */
export function siblingGroup(el: Element): SiblingGroup {
  const parent = el.parentElement
  if (parent === null) return { index: 0, count: 1, same_shape: false, elements: [el] }
  const signature = shapeSignature(el)
  const group = Array.from(parent.children).filter((c) => shapeSignature(c) === signature)
  const index = group.indexOf(el)
  return {
    index: index < 0 ? 0 : index,
    count: group.length,
    same_shape: group.length >= 2,
    elements: group,
  }
}

/** The scope question is asked only when there is a real choice to make. */
export function needsScopeQuestion(group: SiblingSummary): boolean {
  return group.same_shape && group.count >= 2
}

/** "2nd of 3" — used verbatim in the scope popover copy. */
export function ordinal(n: number): string {
  const mod100 = n % 100
  if (mod100 >= 11 && mod100 <= 13) return `${n}th`
  const suffix: Record<number, string> = { 1: 'st', 2: 'nd', 3: 'rd' }
  return `${n}${suffix[n % 10] ?? 'th'}`
}
