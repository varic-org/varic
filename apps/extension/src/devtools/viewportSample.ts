import { SAMPLE_EDGE } from './pixelDiff'
import { fitWithin } from '../capture/cropRect'
import type { DecodedFrame } from '../capture/tabBitmap'
import type { ScrollOffset } from '../types/target'
import type { ViewportSample } from './pixelDiff'

/**
 * A tab screenshot reduced to the small RGB grid the witness compares.
 *
 * The downscale is done by the canvas rather than by hand, and it is doing real work: box
 * filtering a 2880×1800 frame down to 320×200 averages away the antialiasing, the caret and
 * the compression-free-but-still-not-identical rounding that a full-resolution diff would
 * count as change. The thresholds in `pixelDiff.ts` are chosen for the output of THIS step.
 */
export function sampleFrame(frame: DecodedFrame, scroll: ScrollOffset): ViewportSample | null {
  const out = fitWithin(frame, SAMPLE_EDGE)
  const canvas = new OffscreenCanvas(out.w, out.h)
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (ctx === null) return null
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(frame.bitmap, 0, 0, frame.w, frame.h, 0, 0, out.w, out.h)
  const data = ctx.getImageData(0, 0, out.w, out.h).data
  const total = out.w * out.h
  // Alpha dropped: a tab screenshot is opaque, and carrying a constant 255 per sample would
  // be a third more memory to compare for no information at all.
  const rgb = new Uint8ClampedArray(total * 3)
  for (let i = 0; i < total; i++) {
    rgb[i * 3] = data[i * 4]
    rgb[i * 3 + 1] = data[i * 4 + 1]
    rgb[i * 3 + 2] = data[i * 4 + 2]
  }
  return { w: out.w, h: out.h, rgb, scroll }
}
