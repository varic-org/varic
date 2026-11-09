import { EDGE_INSET } from './overlayGeometry'
import type { Point } from '../capture/measureGeometry'
import type { Size } from '../capture/cropRect'

/**
 * Moving a popover out of the way. Every popover covers the page it describes, and the thing
 * under it is as often as not the next thing the designer needs — so it has a drag handle.
 *
 * THE HANDLE IS THE ONLY THING THAT DRAGS: the grip button at the right of the header. The
 * rest of the header is ordinary text. (The whole header dragged for a few hours on
 * 2026-10-13; the owner asked for a dedicated handle.)
 *
 * NO LISTENER RUNS WHILE NOTHING IS PRESSED. `pointermove`, `pointerup`, `pointercancel` and
 * the Esc listener are attached on the handle's `pointerdown` and removed on release. The
 * press is captured, so the release always comes back to the handle: a drag can never arrive
 * at the hit layer as a click and re-pick what the popover was dropped over.
 */

export interface Pos {
  left: number
  top: number
}

/** Below this a press on the handle is a click, and nothing moves. */
export const DRAG_THRESHOLD_PX = 4
/** One arrow-key press on the grip. No modifier step: Shift and Alt are both taken. */
export const KEY_STEP_PX = 16

export const GRIP_LABEL = 'Move this panel. Arrow keys move it, Home puts it back.'
export const MOVED_ANNOUNCEMENT = 'Panel moved.'
export const RESET_ANNOUNCEMENT = 'Panel back beside the selection.'

export function isDrag(from: Point, to: Point, threshold = DRAG_THRESHOLD_PX): boolean {
  return Math.hypot(to.x - from.x, to.y - from.y) >= threshold
}

/** Keep the whole popover inside the viewport. One taller or wider than it pins to the inset. */
export function clampPopover(pos: Pos, size: Size, viewport: Size, inset = EDGE_INSET): Pos {
  const along = (at: number, length: number, room: number): number =>
    Math.max(inset, Math.min(at, room - length - inset))
  return { left: along(pos.left, size.w, viewport.w), top: along(pos.top, size.h, viewport.h) }
}

const KEY_MOVES: Record<string, Pos | undefined> = {
  ArrowLeft: { left: -KEY_STEP_PX, top: 0 },
  ArrowRight: { left: KEY_STEP_PX, top: 0 },
  ArrowUp: { left: 0, top: -KEY_STEP_PX },
  ArrowDown: { left: 0, top: KEY_STEP_PX },
}

/** Where one key press on the grip sends the popover, or null for a key that moves nothing. */
export function keyMove(key: string, pos: Pos): Pos | null {
  const by = KEY_MOVES[key]
  return by === undefined ? null : { left: pos.left + by.left, top: pos.top + by.top }
}

const viewport = (): Size => ({ w: window.innerWidth, h: window.innerHeight })

function put(node: HTMLElement, pos: Pos): Pos {
  const rect = node.getBoundingClientRect()
  const at = clampPopover(pos, { w: rect.width, h: rect.height }, viewport())
  node.style.left = `${at.left}px`
  node.style.top = `${at.top}px`
  return at
}

/** After a resize: pull an open popover back inside, wherever it was put. */
export function reclampPopover(node: HTMLElement): void {
  const rect = node.getBoundingClientRect()
  put(node, { left: rect.left, top: rect.top })
}

export interface DragInit {
  node: HTMLElement
  /** The drag handle: the one control that moves the popover, by pointer or by keys. */
  grip: HTMLElement
  /** Default placement, for Home. */
  home(): void
  announce(message: string): void
}

export interface DragHandle {
  /** Where the designer put it, or null while default placement still applies. */
  moved(): Pos | null
  /** Carry a position in from the shell this one replaces. */
  moveTo(pos: Pos): void
}

export function attachDrag(init: DragInit): DragHandle {
  const { node, grip } = init
  let moved: Pos | null = null
  let release: ((revert: boolean) => void) | null = null

  // The entrance animation carries a transform; once it has run it must never replay, and
  // removing `animation: none` for a drag would restart it on drop. Added once, never removed.
  const settle = (): void => node.classList.add('pop--settled')
  node.addEventListener('animationend', settle)

  // A drag must not take focus off the control that has it; Tab still reaches the handle.
  grip.addEventListener('mousedown', (event) => event.preventDefault())

  grip.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || release !== null) return
    const from = { x: event.clientX, y: event.clientY }
    const rect = node.getBoundingClientRect()
    const origin = { left: rect.left, top: rect.top }
    const before = moved
    let dragging = false

    const onMove = (move: PointerEvent): void => {
      const to = { x: move.clientX, y: move.clientY }
      if (!dragging && !isDrag(from, to)) return
      if (!dragging) {
        dragging = true
        settle()
        node.classList.add('pop--dragging')
      }
      moved = put(node, { left: origin.left + to.x - from.x, top: origin.top + to.y - from.y })
    }
    const onUp = (): void => release?.(false)
    const onCancel = (): void => release?.(true)
    // Capture lost without an up: the handle left the DOM mid-press. Chrome reports that at
    // the handle when it can and at the document when the node is already gone.
    const onLost = (lost: Event): void => {
      if ((lost as PointerEvent).pointerId === event.pointerId) release?.(true)
    }
    const onEsc = (key: KeyboardEvent): void => {
      // The popover was closed under the press (an element vanished, the mode was switched):
      // this listener is on the CUSTOMER's window, so it goes now, and the key is theirs.
      if (!node.isConnected) {
        release?.(true)
        return
      }
      if (key.key !== 'Escape' || !dragging) return
      // The top rung of the ladder: Esc undoes the drag and nothing else.
      key.preventDefault()
      key.stopImmediatePropagation()
      release?.(true)
    }
    release = (revert) => {
      release = null
      grip.removeEventListener('pointermove', onMove)
      grip.removeEventListener('pointerup', onUp)
      grip.removeEventListener('pointercancel', onCancel)
      grip.removeEventListener('lostpointercapture', onLost)
      document.removeEventListener('lostpointercapture', onLost)
      window.removeEventListener('keydown', onEsc, true)
      if (grip.hasPointerCapture(event.pointerId)) grip.releasePointerCapture(event.pointerId)
      node.classList.remove('pop--dragging')
      if (!dragging) return
      if (revert) {
        node.style.left = `${origin.left}px`
        node.style.top = `${origin.top}px`
        moved = before
        return
      }
      init.announce(MOVED_ANNOUNCEMENT)
    }
    grip.setPointerCapture(event.pointerId)
    grip.addEventListener('pointermove', onMove)
    grip.addEventListener('pointerup', onUp)
    grip.addEventListener('pointercancel', onCancel)
    grip.addEventListener('lostpointercapture', onLost)
    document.addEventListener('lostpointercapture', onLost)
    // `window`, capture: ahead of the controller's document listener, whatever has focus.
    window.addEventListener('keydown', onEsc, true)
  })

  grip.addEventListener('keydown', (event) => {
    const rect = node.getBoundingClientRect()
    const to = keyMove(event.key, { left: rect.left, top: rect.top })
    if (to === null && event.key !== 'Home') return
    // Consumed: neither the focus trap nor the page may read an arrow meant for the panel.
    event.preventDefault()
    event.stopPropagation()
    settle()
    if (to === null) {
      moved = null
      init.home()
      init.announce(RESET_ANNOUNCEMENT)
      return
    }
    moved = put(node, to)
    init.announce(MOVED_ANNOUNCEMENT)
  })

  return {
    moved: () => moved,
    moveTo(pos) {
      settle()
      moved = put(node, pos)
    },
  }
}
