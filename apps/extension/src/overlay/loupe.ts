import { LENS_DIAMETER, lensView, outlineInLens, pointInLens } from './loupeGeometry'
import { MAGNIFIER_UNAVAILABLE_LABEL } from '../capture/bitmapSource'
import { PALETTE } from '../ui/tokens'
import { bitmapScale } from '../capture/cropRect'
import { createLensFrames } from './lensFrames'
import { el } from './dom'
import type { Box } from '../capture/elementWalk'
import type { DecodedFrame } from '../capture/tabBitmap'
import type { Point } from '../capture/measureGeometry'
import type { Size } from '../capture/cropRect'

/**
 * The lens: a 4× still of the page beside the pointer, up only while Z is held.
 *
 * THE REAL CURSOR NEVER HIDES. The always-on loupe this replaces hid it and drew its own
 * crosshair, on every pointermove of the mode. This one costs nothing until asked: one shot
 * per physical press, taken when Z goes down, so the picture is fresh rather than "retaken
 * when scrolling settles".
 *
 * NOTHING IS DRAWN WHILE THE SHOT IS OUT. A placeholder would appear, vanish for the shot and
 * come back — three flashes for one — and the cursor is still there to aim with.
 *
 * A scroll or a resize ends it until the next press: the still is of where the page WAS.
 * The two listeners exist only between a press and its release.
 */

export interface LensInit {
  layer: HTMLElement
  /** One clean frame, or the reason there is none. Null when it stopped being wanted first. */
  still(wanted: () => boolean): Promise<DecodedFrame | string | null>
  viewport(): Size
  dpr(): number
}

export interface LensHandle {
  /** Z went down. `outline` is the element a click would take. */
  request(point: Point, outline: Box | null): void
  /** Follow the pointer. Does nothing unless the lens is up. */
  moveTo(point: Point, outline: Box | null): void
  hide(): void
  shown(): boolean
}

export function createLens(init: LensInit): LensHandle {
  const circle = el('div', 'loupe')
  const canvas = document.createElement('canvas')
  canvas.width = LENS_DIAMETER
  canvas.height = LENS_DIAMETER
  circle.append(canvas, el('div', 'loupe__grid'))
  const off = el('div', 'loupe__off', MAGNIFIER_UNAVAILABLE_LABEL)
  const g = canvas.getContext('2d')
  if (g !== null) g.imageSmoothingEnabled = false

  const frames = createLensFrames<DecodedFrame>()
  let listening = false
  let at: Point = { x: 0, y: 0 }
  let outline: Box | null = null

  const paint = (): void => {
    const state = frames.state()
    if (state.kind === 'off' || state.kind === 'pending') return
    if (state.kind === 'refused' || g === null) {
      off.style.left = `${at.x}px`
      off.style.top = `${at.y}px`
      if (!off.isConnected) init.layer.append(off)
      return
    }
    const { frame } = state
    const viewport = init.viewport()
    const view = lensView(at, viewport, frame, bitmapScale(viewport, frame, init.dpr()))
    if (view === null) {
      circle.remove()
      return
    }
    const { source } = view
    g.clearRect(0, 0, LENS_DIAMETER, LENS_DIAMETER)
    g.drawImage(frame.bitmap, source.x, source.y, source.w, source.h, 0, 0, LENS_DIAMETER, LENS_DIAMETER)
    if (outline !== null) {
      const box = outlineInLens(outline, view.sourceCss)
      g.fillStyle = PALETTE.pickSoft
      g.fillRect(box.x, box.y, box.w, box.h)
      g.strokeStyle = PALETTE.pick
      g.lineWidth = 1.5
      g.strokeRect(box.x, box.y, box.w, box.h)
    }
    // The pointer's own point, which is off-centre when the patch was shifted at a page edge.
    const aim = pointInLens(at, view.sourceCss)
    g.fillStyle = PALETTE.pick
    g.fillRect(Math.round(aim.x), 0, 1, LENS_DIAMETER)
    g.fillRect(0, Math.round(aim.y), LENS_DIAMETER, 1)
    circle.style.left = `${view.left}px`
    circle.style.top = `${view.top}px`
    if (!circle.isConnected) init.layer.append(circle)
  }

  const shown = (): boolean => {
    const kind = frames.state().kind
    return kind === 'shown' || kind === 'refused'
  }

  const hide = (): void => {
    frames.release()
    circle.remove()
    off.remove()
    if (!listening) return
    listening = false
    window.removeEventListener('scroll', hide, true)
    window.removeEventListener('resize', hide)
  }

  return {
    request(point, box) {
      hide()
      at = point
      outline = box
      listening = true
      window.addEventListener('scroll', hide, { capture: true, passive: true })
      window.addEventListener('resize', hide, { passive: true })
      frames.request(init.still, paint)
    },
    moveTo(point, box) {
      if (!shown()) return
      at = point
      outline = box
      paint()
    },
    hide,
    shown,
  }
}
