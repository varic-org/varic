import type { Rect } from '../types/target'

/**
 * The CSS-pixel → device-pixel arithmetic behind every crop and the loupe.
 *
 * THE CLASSIC BUG THIS FILE EXISTS TO PREVENT: `chrome.tabs.captureVisibleTab` returns the
 * viewport in DEVICE pixels; every rect the overlay has is in CSS pixels. On a 2× display a
 * crop taken with the CSS rect is the top-left quarter of what the designer drew a box around,
 * and it looks plausible enough to ship.
 *
 * AND THE REASON `devicePixelRatio` ALONE IS NOT THE ANSWER. Chrome caps the returned bitmap
 * on very large or very high-density viewports, and page zoom moves dpr without moving the
 * capture. So the scale is DERIVED from the bitmap we actually got — `bitmap.w / viewport.w` —
 * and `dpr` is only the fallback for when the viewport width is unknown. A measured ratio
 * cannot disagree with the bitmap in hand; an assumed one can, silently.
 */

export interface DeviceRect {
  x: number
  y: number
  w: number
  h: number
}

export interface Size {
  w: number
  h: number
}

/**
 * Longest edge of an encoded crop. 1600 keeps a full-width region on a 2× laptop at native
 * resolution (a 1440px-wide viewport is 2880 device px, so a half-width region is 1440) while
 * bounding the pathological case — a full-viewport region on a 4× display would otherwise be
 * 5760px wide and tens of megabytes. Nothing downstream reads a crop at more than screen size.
 */
export const MAX_CROP_EDGE = 1600

/** WebP at 0.8: ~4× smaller than PNG on screenshot content with no visible artefacting. */
export const CROP_MEDIA_TYPE = 'image/webp'
export const CROP_QUALITY = 0.8

/**
 * The upload cap, mirrored. MUST equal `MAX_ASSET_BYTES` in
 * `services/backend/devtools/extension/assets.py` — `cropImage.test.ts` asserts it against
 * that file, because a comment saying "keep these in sync" has already failed once in this
 * codebase and a drift here is a crop refused with a 400 after the work was done.
 *
 * WHY THE CLIENT ENFORCES A SERVER CAP. We MAKE this image. Sending one we know the server
 * will refuse, and finding out after the designer pressed Build, is choosing to fail late
 * for no reason — the encoder can simply try again smaller. The server keeps its own check
 * because it must never trust a client it does not control; this one exists so a designer
 * never meets it.
 */
export const MAX_CROP_BYTES = 2 * 1024 * 1024

/**
 * How a crop is made to fit, in order. The first attempt is the quality we actually want;
 * each later one gives up something, and the ladder is FIXED and short rather than a binary
 * search so that the same region always produces the same bytes.
 *
 * Quality first, then pixels. A designer marking up a screenshot cares more about which
 * elements are legible than about compression artefacts, and dropping to half scale is the
 * step that loses text.
 */
export const CROP_ATTEMPTS: readonly { scale: number; quality: number }[] = [
  { scale: 1, quality: CROP_QUALITY },
  { scale: 1, quality: 0.6 },
  { scale: 1, quality: 0.45 },
  { scale: 0.75, quality: 0.6 },
  { scale: 0.5, quality: 0.6 },
]

/**
 * The scale from CSS pixels to bitmap pixels. Measured from the bitmap, not assumed from dpr.
 */
export function bitmapScale(viewport: Size, bitmap: Size, dpr: number): number {
  if (viewport.w > 0 && bitmap.w > 0) return bitmap.w / viewport.w
  return dpr > 0 ? dpr : 1
}

/**
 * A CSS rect placed on the bitmap, clamped to it.
 *
 * Outward rounding (floor the origin, ceil the far edge) rather than `Math.round` on both:
 * rounding both can drop the last row of a 1px border, and a crop of a hairline that is
 * missing the hairline is the one thing a crop of a hairline is for.
 *
 * Returns null when the clamp leaves nothing — a rect entirely off the bitmap (drawn, then
 * scrolled away) is an absence with a reason, never a 0×0 image.
 */
export function toDeviceRect(rect: Rect, scale: number, bitmap: Size): DeviceRect | null {
  const left = Math.max(0, Math.floor(rect.x * scale))
  const top = Math.max(0, Math.floor(rect.y * scale))
  const right = Math.min(bitmap.w, Math.ceil((rect.x + rect.w) * scale))
  const bottom = Math.min(bitmap.h, Math.ceil((rect.y + rect.h) * scale))
  const w = right - left
  const h = bottom - top
  if (w <= 0 || h <= 0) return null
  return { x: left, y: top, w, h }
}

export interface Fitted extends Size {
  /** 1 when the source already fits. Never above 1 — a crop is never upscaled. */
  scale: number
}

/** The output size for a source capped at `maxEdge` on its longest side. */
export function fitWithin(size: Size, maxEdge: number = MAX_CROP_EDGE): Fitted {
  const longest = Math.max(size.w, size.h)
  if (longest <= maxEdge || longest === 0) return { w: size.w, h: size.h, scale: 1 }
  const scale = maxEdge / longest
  return {
    // At least 1px on the short edge: a 4000×2 strip must not round to a zero-height canvas.
    w: Math.max(1, Math.round(size.w * scale)),
    h: Math.max(1, Math.round(size.h * scale)),
    scale,
  }
}
