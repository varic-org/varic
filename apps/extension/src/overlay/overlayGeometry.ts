import { boxOf } from '../capture/elementWalk'
import type { Box } from '../capture/elementWalk'

/**
 * Keeping our boxes on their elements.
 *
 * Everything is `position: fixed` in VIEWPORT coordinates from `getBoundingClientRect()`,
 * never document coordinates plus scroll math: `position: sticky` headers, scroll containers
 * and transformed ancestors make that arithmetic wrong on roughly a third of real sites.
 *
 * The repositioning driver is a rAF loop, NOT a `scroll` listener. A scroll listener misses
 * transform-driven movement, which is most modern scroll animation, and misses layout the
 * page changes on its own. The loop runs only while something is being tracked.
 */

export interface TrackHandle {
  stop(): void
}

export interface TrackOptions {
  /** Called every frame the geometry actually changed. */
  onFrame(boxes: Box[]): void
  /** Called once when a tracked element leaves the DOM or collapses to 0x0 for two frames. */
  onLost(): void
}

function same(a: Box[], b: Box[]): boolean {
  if (a.length !== b.length) return false
  return a.every((box, i) => {
    const other = b[i]
    return (
      Math.abs(box.left - other.left) < 0.5 &&
      Math.abs(box.top - other.top) < 0.5 &&
      Math.abs(box.width - other.width) < 0.5 &&
      Math.abs(box.height - other.height) < 0.5
    )
  })
}

export function isGone(el: Element, box: Box): boolean {
  return !el.isConnected || (box.width === 0 && box.height === 0)
}

/**
 * Track one or more elements until `stop()`.
 *
 * The 0x0 check needs TWO consecutive frames before declaring the element gone: a single
 * frame at 0x0 is what an element looks like mid-transition, and closing the designer's
 * popover because the page ran an animation would be its own bug.
 */
export function trackElements(elements: Element[], options: TrackOptions): TrackHandle {
  let running = true
  let previous: Box[] = []
  let zeroFrames = 0
  let frame = 0

  const tick = (): void => {
    if (!running) return
    const boxes = elements.map(boxOf)
    const gone = elements.some((el, i) => isGone(el, boxes[i]))
    if (gone) {
      zeroFrames++
      if (zeroFrames >= 2) {
        running = false
        options.onLost()
        return
      }
    } else {
      zeroFrames = 0
    }
    if (!same(boxes, previous)) {
      previous = boxes
      options.onFrame(boxes)
    }
    frame = requestAnimationFrame(tick)
  }
  frame = requestAnimationFrame(tick)

  return {
    stop() {
      running = false
      cancelAnimationFrame(frame)
    },
  }
}

export function placeBox(node: HTMLElement, box: Box): void {
  node.style.left = `${box.left}px`
  node.style.top = `${box.top}px`
  node.style.width = `${box.width}px`
  node.style.height = `${box.height}px`
}

export const EDGE_INSET = 8
export const POPOVER_GAP = 12

/**
 * Where a popover goes relative to its selection: below by default, flipped above when it
 * would overflow the bottom, docked to the viewport bottom-centre when it fits neither
 * (which is what a tall element does to every other placement rule).
 */
export function placePopover(node: HTMLElement, box: Box, view: Window = window): void {
  const size = node.getBoundingClientRect()
  const below = box.bottom + POPOVER_GAP
  const above = box.top - POPOVER_GAP - size.height
  let top: number
  if (below + size.height <= view.innerHeight - EDGE_INSET) top = below
  else if (above >= EDGE_INSET) top = above
  else top = view.innerHeight - size.height - POPOVER_GAP

  const maxLeft = view.innerWidth - size.width - EDGE_INSET
  const left = Math.min(Math.max(box.left, EDGE_INSET), Math.max(EDGE_INSET, maxLeft))
  node.style.left = `${left}px`
  node.style.top = `${Math.max(EDGE_INSET, top)}px`
}

/** The one box that holds both. */
export function unionBox(a: Box, b: Box): Box {
  const left = Math.min(a.left, b.left)
  const top = Math.min(a.top, b.top)
  const right = Math.max(a.right, b.right)
  const bottom = Math.max(a.bottom, b.bottom)
  return { left, top, right, bottom, width: right - left, height: bottom - top }
}

/**
 * A place for a popover that covers NONE of `box`: below it, else above, else to its right,
 * else to its left. Null when no side has room — the caller falls back to `placePopover`.
 *
 * For the distance popover, where `box` is both measured elements and the gap between them:
 * opening on top of the two things just measured hides the measurement it is asking about.
 */
export function clearPosition(
  size: { w: number; h: number },
  box: Box,
  viewport: { w: number; h: number },
): { left: number; top: number } | null {
  const fit = (at: number, length: number, room: number): number =>
    Math.max(EDGE_INSET, Math.min(at, room - length - EDGE_INSET))
  const left = fit(box.left, size.w, viewport.w)
  const top = fit(box.top, size.h, viewport.h)
  if (box.bottom + POPOVER_GAP + size.h <= viewport.h - EDGE_INSET) return { left, top: box.bottom + POPOVER_GAP }
  if (box.top - POPOVER_GAP - size.h >= EDGE_INSET) return { left, top: box.top - POPOVER_GAP - size.h }
  if (box.right + POPOVER_GAP + size.w <= viewport.w - EDGE_INSET) return { left: box.right + POPOVER_GAP, top }
  if (box.left - POPOVER_GAP - size.w >= EDGE_INSET) return { left: box.left - POPOVER_GAP - size.w, top }
  return null
}

/** `placePopover`, but clear of all of `avoid` when any side of it has room. */
export function placeClearOf(node: HTMLElement, avoid: Box, fallback: Box, view: Window = window): void {
  const size = node.getBoundingClientRect()
  const at = clearPosition({ w: size.width, h: size.height }, avoid, { w: view.innerWidth, h: view.innerHeight })
  if (at === null) {
    placePopover(node, fallback, view)
    return
  }
  node.style.left = `${at.left}px`
  node.style.top = `${at.top}px`
}

/** The tag chip sits above its box, and flips below when there is no room above. */
export function placeChip(node: HTMLElement, box: Box): void {
  const above = box.top - 24
  node.style.left = `${Math.max(EDGE_INSET, box.left - 1.5)}px`
  node.style.top = `${above < 26 ? box.bottom + 4 : above}px`
}
