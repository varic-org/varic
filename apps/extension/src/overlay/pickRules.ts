import type { Gap } from '../capture/measureGeometry'

/**
 * The decisions of the merged Pick mode, pure. ONE LAW: SHIFT DECIDES. A plain click always
 * picks one element; a Shift-click always sets or completes a measurement — in every state.
 * `pickMode.ts` does what these functions say and nothing else, so the table can be pinned
 * in Node, where the mode itself (DOM, rAF) cannot run: what a click means, what the pointer
 * shows while it moves, what a click on nothing does, and what Esc lets go of.
 */

/** idle: nothing chosen. anchored: first element of a measurement. picked: pick popover open.
 *  measured: two elements named, distance popover open. */
export type PickState = 'idle' | 'anchored' | 'picked' | 'measured'

export type ClickIntent = 'pick' | 'anchor' | 'measure' | 'ignore' | 'refuse-dirty'

export interface ClickFacts {
  shift: boolean
  /** The clicked element is one already chosen: the anchor, the picked one, or either measured one. */
  sameElement: boolean
  /** The pick popover holds unsaved steps or text. */
  dirty: boolean
}

export function clickIntent(state: PickState, facts: ClickFacts): ClickIntent {
  if (!facts.shift) return 'pick'
  if (state === 'idle') return 'anchor'
  if (facts.sameElement) return 'ignore'
  // Measuring starts from the page as it is, and a live preview has already changed it.
  if (state === 'picked' && facts.dirty) return 'refuse-dirty'
  return 'measure'
}

/**
 * WAS SHIFT DOWN FOR THIS CLICK? At EITHER end of it. A designer letting go of Shift a few
 * milliseconds before the mouse button meant a Shift-click; read at the click alone it
 * became a plain click, picked the second element and threw the first pick away.
 */
export function isShiftClick(shiftAtPress: boolean, shiftAtRelease: boolean): boolean {
  return shiftAtPress || shiftAtRelease
}

/** A click that landed on nothing pickable: a plain one still lets go of whatever is open. */
export function clickOnNothing(state: PickState, shift: boolean): 'ignore' | 'idle' {
  return shift || state === 'idle' ? 'ignore' : 'idle'
}

/**
 * What a pointer move draws. `pick`: the hover box, chip and sibling outlines. `measure`: the
 * live gap from the first element to the hovered one — whenever there IS a first element and
 * Shift is held, so the drawing always says what a Shift-click would measure. `none`: a
 * popover is up and the page under it is not being aimed at.
 *
 * With an element picked, the popover stays exactly where it is while this draws. ("Peek" —
 * the popover stepping aside while Shift was held — was cut on 2026-10-13: it hid a field
 * mid-word. The drag handle is how a popover gets out of the way.)
 */
export type HoverKind = 'none' | 'pick' | 'measure'

export function hoverKind(state: PickState, shift: boolean): HoverKind {
  if (state === 'idle') return 'pick'
  if (state === 'anchored') return shift ? 'measure' : 'pick'
  return state === 'picked' && shift ? 'measure' : 'none'
}

/**
 * One rung per press. `close`: a popover is open — close it, and hand focus back to the dock.
 * `drop`: only an anchor is held — let it go, focus untouched. `disarm`: nothing is chosen.
 */
export function escTarget(state: PickState): 'close' | 'drop' | 'disarm' {
  if (state === 'idle') return 'disarm'
  return state === 'anchored' ? 'drop' : 'close'
}

export const HINT_IDLE = 'Click to change an element · Shift-click two to measure between them'
export const HINT_ANCHORED = 'Shift-click the second element · Esc to drop the first'

/** The hint pill, or null when a popover is the thing to read. */
export function hintFor(state: PickState): string | null {
  if (state === 'idle') return HINT_IDLE
  return state === 'anchored' ? HINT_ANCHORED : null
}

/** The lens shows where the page is what is being read: no popover up. */
export function lensAllowed(state: PickState): boolean {
  return state === 'idle' || state === 'anchored'
}

export const DIRTY_TOAST = 'Add or cancel this change first — measuring starts from the page as it is.'

export function anchorAnnouncement(selector: string): string {
  return `Measuring from ${selector}. Shift-click the second element.`
}

export function candidateAnnouncement(
  selector: string,
  size: { w: number; h: number },
  gap: Gap,
  anchor: string,
): string {
  const head = `${selector}, ${Math.round(size.w)} by ${Math.round(size.h)} pixels`
  if (gap.kind === 'overlap') return `${head}, overlaps`
  if (gap.kind === 'nested') return `${head}, inside ${anchor}`
  return `${head}, ${Math.round(gap.distance)}px from ${anchor}`
}
