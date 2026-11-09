import type { Box } from './elementWalk'
import type { ImageEvidence } from './bitmapSource'
import type { Rect } from '../types/target'

/**
 * The pick crop (EVIDENCE_THROUGH_PLAN §6.2): pick was the ONE mode shipping no picture at
 * all — `crop_asset_id` was plumbed end-to-end and dormant. This module is the pick-specific
 * arithmetic (element box + generous context, clamped to the viewport) and the race guard,
 * kept out of `pickMode.ts` because a mode file cannot be unit-tested without a DOM and this
 * logic is exactly the kind that fails silently.
 *
 * THE RACE GUARD is a generation counter, ported from Draw mode (removed 2026-10-13; this is
 * now its only home). The crop is a full round
 * trip — worker message, captureVisibleTab, an rAF hide/show, a decode, the encode ladder —
 * typically hundreds of ms, and the designer is free to submit, cancel, or pick a DIFFERENT
 * element across that await. A crop that resolves into the wrong pick would put element A's
 * screenshot-with-ring on element B's mark: worse than no picture, because it reads as
 * evidence. So: every `start` and every `reset` bumps the generation, a resolving crop keeps
 * only if its generation is still current, and a submit that arrives before the crop lands
 * simply carries no image — the mark never waits, never blocks, never mis-attaches.
 */

/**
 * Context around the element, in CSS px. Generous on purpose: the agent reading the crop
 * needs to see what the element sits BESIDE — a ring around a lone button crops away the
 * nav bar that makes it findable.
 */
export const PICK_CONTEXT_PADDING = 80

/**
 * The crop rect for a picked element: its box plus context, clamped to the viewport —
 * `captureVisibleTab` photographs the viewport, so anything outside it is not in the bitmap.
 */
export function contextRect(
  box: Box,
  viewport: { w: number; h: number },
  padding: number = PICK_CONTEXT_PADDING,
): Rect {
  const left = Math.max(0, box.left - padding)
  const top = Math.max(0, box.top - padding)
  const right = Math.min(viewport.w, box.right + padding)
  const bottom = Math.min(viewport.h, box.bottom + padding)
  return { x: left, y: top, w: Math.max(0, right - left), h: Math.max(0, bottom - top) }
}

/** The element's own box as a Rect — the ring the encoder composites. */
export function ringRect(box: Box): Rect {
  return { x: box.left, y: box.top, w: box.width, h: box.height }
}

export interface PickCrop {
  /** Begin a crop for a NEWLY picked element. Supersedes anything still in flight. */
  start(take: (wanted: () => boolean) => Promise<ImageEvidence>): void
  /** The evidence for the CURRENT pick — undefined while in flight, superseded, or reset. */
  taken(): ImageEvidence | undefined
  /** Drop what is held or in flight. A submit after this carries no crop. */
  reset(): void
}

export function createPickCrop(): PickCrop {
  let generation = 0
  let image: ImageEvidence | undefined
  return {
    start(take) {
      const mine = ++generation
      image = undefined
      // `wanted` goes to the shot queue: a crop still waiting its turn when the pick is
      // superseded or abandoned is never photographed at all.
      void take(() => mine === generation).then(
        (result) => {
          if (mine === generation) image = result
        },
        // `pixels.crop` never rejects by contract; if something upstream ever does, a
        // missing crop is a fact about the capture, never an error that loses the pick.
        () => undefined,
      )
    },
    taken: () => image,
    reset() {
      generation += 1
      image = undefined
    },
  }
}
