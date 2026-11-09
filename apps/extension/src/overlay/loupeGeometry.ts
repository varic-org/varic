import { EDGE_INSET } from './overlayGeometry'
import { toDeviceRect } from '../capture/cropRect'
import type { Box } from '../capture/elementWalk'
import type { DeviceRect, Size } from '../capture/cropRect'
import type { Point } from '../capture/measureGeometry'
import type { Rect } from '../types/target'

/**
 * Where the lens sits and which patch of the frame it magnifies. Pure: the view above it
 * does nothing but position a node and blit a source rect.
 *
 * THE LENS IS BESIDE THE POINTER, NEVER ON IT. The old loupe sat centred on the cursor and
 * hid the real one behind its own crosshair, which made every pick a guess about what was
 * underneath. This one is up and to the right, flips at the top and right edges, and by
 * construction never contains the point it is magnifying.
 */

export const LENS_DIAMETER = 132
/** 4×: a 33 CSS px field of view. */
export const LENS_ZOOM = 4
/** Clear air between the pointer and the nearest edge of the lens. */
export const LENS_CLEARANCE = 22

export interface LensView {
  /** The patch of the bitmap to magnify, in bitmap pixels. */
  source: DeviceRect
  /** The same patch in CSS px — what the outline and the crosshair are placed against. */
  sourceCss: Rect
  /** Top-left of the lens, in CSS pixels, fixed-positioned. */
  left: number
  top: number
}

export function lensPlacement(point: Point, viewport: Size, inset = EDGE_INSET): { left: number; top: number } {
  let left = point.x + LENS_CLEARANCE
  let top = point.y - LENS_DIAMETER - LENS_CLEARANCE
  if (left + LENS_DIAMETER > viewport.w - inset) left = point.x - LENS_CLEARANCE - LENS_DIAMETER
  if (top < inset) top = point.y + LENS_CLEARANCE
  return { left, top }
}

/**
 * The magnified patch is `LENS_DIAMETER / LENS_ZOOM` CSS px across. At the edges of the page
 * it is SHIFTED inward rather than clipped: shrinking it would silently change the zoom factor,
 * and a magnifier whose stated 4× is sometimes 3× is a magnifier nobody can read a size off.
 */
export function lensView(point: Point, viewport: Size, bitmap: Size, scale: number): LensView | null {
  const side = LENS_DIAMETER / LENS_ZOOM
  const wanted = { x: point.x - side / 2, y: point.y - side / 2, w: side, h: side }
  const sideDev = Math.max(1, Math.round(side * scale))
  if (bitmap.w < sideDev || bitmap.h < sideDev) return null
  const clamped = toDeviceRect(wanted, scale, bitmap)
  if (clamped === null) return null
  const source: DeviceRect = {
    x: Math.min(Math.max(0, clamped.x), bitmap.w - sideDev),
    y: Math.min(Math.max(0, clamped.y), bitmap.h - sideDev),
    w: sideDev,
    h: sideDev,
  }
  const sourceCss = { x: source.x / scale, y: source.y / scale, w: source.w / scale, h: source.h / scale }
  return { source, sourceCss, ...lensPlacement(point, viewport) }
}

/** A page point, in lens pixels. Off-centre exactly when the patch was shifted at an edge. */
export function pointInLens(point: Point, sourceCss: Rect, zoom = LENS_ZOOM): Point {
  return { x: (point.x - sourceCss.x) * zoom, y: (point.y - sourceCss.y) * zoom }
}

/** The hovered element's box, in lens pixels: the picture says which element a click takes. */
export function outlineInLens(box: Box, sourceCss: Rect, zoom = LENS_ZOOM): Rect {
  return {
    x: (box.left - sourceCss.x) * zoom,
    y: (box.top - sourceCss.y) * zoom,
    w: box.width * zoom,
    h: box.height * zoom,
  }
}
