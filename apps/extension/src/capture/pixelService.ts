import { absentImage } from './bitmapSource'
import { bitmapScale } from './cropRect'
import { createOverlayShot } from './overlayShot'
import { createShotQueue } from './shotQueue'
import { decodeShot, requestShot, settledShot } from './tabBitmap'
import { cropFrame } from './cropImage'
import { sampleFrame } from '../devtools/viewportSample'
import { shelveCrop } from './cropAsset'
import type { CropOptions } from './cropImage'
import type { DecodedFrame } from './tabBitmap'
import type { ImageEvidence } from './bitmapSource'
import type { Rect } from '../types/target'
import type { ViewportSample } from '../devtools/pixelDiff'
import type { ViewportShot } from '../types/messages'

/**
 * The one place the page asks for pixels. Three consumers: pick and region crops, the lens's
 * still, and the DevTools witness's Start/Capture shots. ONE mechanism for all of them.
 *
 * EVERY SHOT HIDES OUR OWN OVERLAY FIRST — `captureVisibleTab` photographs the composited
 * tab, and our shadow root is in that composite. It is hidden by a CURTAIN inside the shadow
 * root: `data-shot` on the host, and the sheet takes every layer but the hit layer to
 * `opacity: 0` (overlayStyles.ts). Three reasons it is done there and not on the host:
 *
 * - An inline `display: none !important` on the host DOES NOTHING. `overlayTokens.ts` says
 *   `:host { display: block !important }`, and between two important declarations the one
 *   from the inner tree wins. That was the hide until 2026-10-13, for every shot: a pick's
 *   raw frame carried our hover box, tag chip and dock, and EVERY DevTools witness frame
 *   carried the "Reading what changed…" toast — the pixel verdict was diffing our own chrome.
 * - The hit layer paints nothing, so it stays up: a click during a shot is still swallowed.
 * - `opacity`, not `visibility`: a pick's popover takes focus in the very frame its crop is
 *   being shot, and Chrome will not focus (and blurs) a `visibility: hidden` element.
 *
 * THE CURTAIN IS NOT RAISED OVER NOTHING. With none of our layers painted — the usual state
 * of a DevTools recording, where no picker is armed and the last toast has gone — there is
 * nothing to hide, so there is no blink and no two-frame wait either.
 *
 * Every shot goes through ONE QUEUE (`shotQueue.ts`), so two can never interleave their
 * hide/show nor trip Chrome's two-a-second quota, and every shot SETTLES (`settledShot`): a
 * worker that never answers is a refused shot after three seconds, not a curtain left up.
 *
 * NOTHING HERE THROWS. Every failure — `activeTab` lapsed on navigation, a `chrome://` page,
 * a minimised window, a rect scrolled off screen — comes back as a stated absence with a
 * reason a human can read. A missing crop is a fact about the capture; it is never an error
 * that loses the mark the designer just made.
 */

export { SHOT_ATTRIBUTE } from './overlayShot'

export interface PixelService {
  /**
   * The overlay's host, and whether anything of ours is on screen right now. Asked before
   * every shot: with nothing painted the curtain is not raised at all.
   */
  setHost(element: HTMLElement | null, painted?: () => boolean): void
  /**
   * One clean frame for the lens, or the reason there is none. The caller owns the bitmap
   * and closes it. Null when `wanted` went false before the shot's turn came.
   */
  still(wanted: () => boolean): Promise<DecodedFrame | string | null>
  /** A crop of `rect`, shelved and referenced. Never throws. `options.ring` composites the
   * pick highlight into the encoded bytes — see `cropImage.ts`. */
  crop(
    rect: Rect,
    viewport: { w: number; h: number },
    dpr: number,
    options?: CropOptions,
    /** False once the crop is superseded: a queued shot nobody wants is never taken. */
    wanted?: () => boolean,
  ): Promise<ImageEvidence>
  /** A downscaled viewport sample for the pixel witness. Null when no shot was possible. */
  sample(scroll: { x: number; y: number }): Promise<ViewportSample | null>
}

type Shot = ViewportShot

/** Returned for a crop nobody wanted by the time its turn came. Never shown: it is dropped. */
export const CROP_SUPERSEDED = 'superseded before it was taken'

export function createPixelService(): PixelService {
  let host: HTMLElement | null = null
  let painted: () => boolean = () => true
  const wait = (ms: number): Promise<void> => new Promise<void>((resolve) => window.setTimeout(resolve, ms))
  const queue = createShotQueue({ now: () => Date.now(), wait })
  const shot = createOverlayShot({
    queue,
    host: () => host,
    painted: () => painted(),
    frame: () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
    capture: () => settledShot(requestShot('png'), wait),
  })

  async function decoded(shot: Shot): Promise<DecodedFrame | string> {
    if (shot.ok === false) return shot.error
    try {
      return await decodeShot(shot.data_url)
    } catch (err) {
      return String(err)
    }
  }
  /** A shot as a frame, a reason, or null when dropped. Never rejects. */
  const shotFrame = (wanted?: () => boolean): Promise<DecodedFrame | string | null> =>
    shot(wanted).then(
      (shot) => (shot === null ? null : decoded(shot)),
      (err: unknown) => String(err),
    )

  return {
    setHost(element, isPainted = () => true) {
      host = element
      painted = isPainted
    },
    still: (wanted) => shotFrame(wanted),
    async crop(rect, viewport, dpr, options, wanted) {
      const frame = await shotFrame(wanted)
      if (frame === null) return absentImage(CROP_SUPERSEDED)
      if (typeof frame === 'string') return absentImage(frame)
      try {
        const outcome = await cropFrame(frame, rect, bitmapScale(viewport, frame, dpr), options)
        // The REASON comes from the encoder now. "Off screen" and "will not compress small
        // enough" are different facts with different remedies, and this used to report the
        // first for both — advice that cannot work is worse than no advice.
        if (!outcome.ok) return absentImage(outcome.reason)
        return await shelveCrop(outcome.crop)
      } catch (err) {
        return absentImage(String(err))
      } finally {
        frame.bitmap.close()
      }
    },
    async sample(scroll) {
      // Never droppable, so never null; a refusal or a timeout is `null` to the witness,
      // which then reads geometry instead (`pixelWitness.ts`).
      const frame = await shotFrame()
      if (frame === null || typeof frame === 'string') return null
      try {
        return sampleFrame(frame, scroll)
      } finally {
        frame.bitmap.close()
      }
    },
  }
}
