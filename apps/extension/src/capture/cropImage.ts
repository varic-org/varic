import {
  CROP_ATTEMPTS,
  CROP_MEDIA_TYPE,
  MAX_CROP_BYTES,
  fitWithin,
  toDeviceRect,
} from './cropRect'
import type { DecodedFrame } from './tabBitmap'
import type { Rect } from '../types/target'

/**
 * A region rect plus a held tab bitmap becomes encoded image bytes. The arithmetic is all in
 * `cropRect.ts`; this file is the canvas call that cannot be unit-tested without a renderer,
 * and it is deliberately thin for exactly that reason.
 *
 * `OffscreenCanvas`, not a `<canvas>` element: nothing is appended to the customer's document,
 * so there is no node for a host page's mutation observer to trip over and no layout to force.
 *
 * ENCODES TO FIT, and that is not an optimisation. The upload endpoint refuses anything over
 * `MAX_ASSET_BYTES` with a 400, and the old single-shot encode could produce a crop over it —
 * a full-width photographic region on a dense display. The designer found out after pressing
 * Build, about an image we chose the encoding for. We make this file; making one the server
 * will take is our job, not theirs.
 *
 * NEVER RETURNS A BARE NULL. Every failure carries the sentence a human reads: "off screen"
 * and "could not be compressed small enough" are different facts and the panel says which.
 */

export interface CropBytes {
  bytes: Uint8Array
  media_type: string
  w: number
  h: number
  /** Attempts spent. 1 is the quality we wanted; more means something was given up. */
  attempts: number
}

export type CropOutcome = { ok: true; crop: CropBytes } | { ok: false; reason: string }

/**
 * The pick crop's highlight ring (EVIDENCE_THROUGH_PLAN §6.2), COMPOSITED IN THE ENCODER.
 * The alternative — leaving the overlay's selection box visible during the shot — fights
 * `cleanShot`'s whole design, and would photograph every other piece of our chrome too.
 * Drawn between `drawImage` and `convertToBlob`, from constants only: the same input frame
 * and rects always produce the same bytes.
 */
export const RING_COLOR = '#3D7A58'
export const RING_STROKE = 2.5
export const RING_RADIUS = 4

export interface CropOptions {
  /** Ring rect in CSS px (same space as `rect`) — usually the picked element's box. */
  ring?: Rect
}

function drawRing(
  ctx: OffscreenCanvasRenderingContext2D,
  ring: { x: number; y: number; w: number; h: number },
  source: { x: number; y: number; w: number; h: number },
  canvas: { width: number; height: number },
): void {
  // The ring arrives in device px on the full bitmap; the canvas holds only `source`,
  // possibly downscaled. Same mapping as the image itself, so the ring lands on the pixels
  // it was measured against.
  const kx = canvas.width / source.w
  const ky = canvas.height / source.h
  ctx.strokeStyle = RING_COLOR
  ctx.lineWidth = RING_STROKE
  ctx.beginPath()
  ctx.roundRect((ring.x - source.x) * kx, (ring.y - source.y) * ky, ring.w * kx, ring.h * ky, RING_RADIUS)
  ctx.stroke()
}

async function encodeAt(
  frame: DecodedFrame,
  source: { x: number; y: number; w: number; h: number },
  out: { w: number; h: number },
  quality: number,
  ring: { x: number; y: number; w: number; h: number } | null,
): Promise<{ bytes: Uint8Array; media_type: string } | null> {
  const canvas = new OffscreenCanvas(Math.max(1, Math.round(out.w)), Math.max(1, Math.round(out.h)))
  const ctx = canvas.getContext('2d')
  if (ctx === null) return null
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(
    frame.bitmap,
    source.x,
    source.y,
    source.w,
    source.h,
    0,
    0,
    canvas.width,
    canvas.height,
  )
  if (ring !== null) drawRing(ctx, ring, source, canvas)
  const blob = await canvas.convertToBlob({ type: CROP_MEDIA_TYPE, quality })
  // `blob.type`, not CROP_MEDIA_TYPE: convertToBlob falls back to PNG when an encoder is
  // missing, and a packet that says "webp" over PNG bytes is a lie the backend cannot detect.
  return { bytes: new Uint8Array(await blob.arrayBuffer()), media_type: blob.type }
}

export async function cropFrame(
  frame: DecodedFrame,
  rect: Rect,
  scale: number,
  options: CropOptions = {},
): Promise<CropOutcome> {
  const source = toDeviceRect(rect, scale, frame)
  if (source === null) {
    return { ok: false, reason: 'the region was off screen when the screenshot was taken' }
  }
  // Same CSS→device mapping as the crop itself. A ring the clamp leaves nothing of (the
  // element scrolled off) is silently omitted — the crop is still the evidence it was.
  const ring = options.ring === undefined ? null : toDeviceRect(options.ring, scale, frame)
  const full = fitWithin(source)

  let smallest: { bytes: Uint8Array; media_type: string; w: number; h: number } | null = null
  for (const [index, attempt] of CROP_ATTEMPTS.entries()) {
    const out = { w: full.w * attempt.scale, h: full.h * attempt.scale }
    const encoded = await encodeAt(frame, source, out, attempt.quality, ring)
    if (encoded === null) {
      return { ok: false, reason: 'this browser could not give us a canvas to crop with' }
    }
    const sized = { ...encoded, w: Math.max(1, Math.round(out.w)), h: Math.max(1, Math.round(out.h)) }
    if (sized.bytes.length <= MAX_CROP_BYTES) {
      return { ok: true, crop: { ...sized, attempts: index + 1 } }
    }
    // Kept so the failure can say how close it got. The ladder only ever shrinks, so the
    // last attempt is always the smallest.
    smallest = sized
  }

  const kb = Math.round((smallest?.bytes.length ?? 0) / 1024)
  const cap = Math.round(MAX_CROP_BYTES / 1024)
  return {
    ok: false,
    reason:
      `this region is still ${kb}KB at the smallest we will encode it and the limit is ` +
      `${cap}KB — select a smaller area, or take the mark without a screenshot`,
  }
}
