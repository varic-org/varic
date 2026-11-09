import { HELD_NONE, isEditable, reduceHeld } from './heldKeys'
import { clear, el } from './dom'
import { createModeDock, isMode } from './modeDock'
import { createOverlayHost } from './overlayHost'
import { createPickMode } from './pickMode'
import { createRegionMode } from './regionMode'
import { dismissToast, mountToasts } from './toast'
import { reclampPopover } from './popoverDrag'
import type { Held, HeldEvent } from './heldKeys'
import type { CaptureSubmission, ModeContext, ModeFactory, ModeHandlers } from './modeContext'
import type { Mode } from './modeDock'
import type { OverlayHost } from './overlayHost'
import type { PixelService } from '../capture/pixelService'

/**
 * ONE overlay, two modes.
 *
 * Everything shared lives here: the shadow host, the full-viewport hit layer, the mode dock,
 * the document key listener and the Esc ladder's bottom rungs. A mode is a set of handlers
 * over them (`modeContext.ts`), never its own controller — a controller each would mean a
 * shadow root each competing for `documentElement`, and that many chances to leave a hit
 * layer armed over a customer's page.
 *
 * INPUT (§1.5, corrected by §0.1 item 2). While a mode is armed, a hit layer inside our
 * CLOSED shadow root takes every pointer event, so a capture can never navigate the
 * customer's router or submit their form — the page simply does not see the event, which is
 * strictly stronger than intercepting it and remembering to `preventDefault`. Under the layer
 * we hit test with `elementFromPoint`, toggling our own `pointer-events` off for that call.
 *
 * Keys are different: focus can be anywhere, so `keydown` is a document capture-phase
 * listener. Every event raised inside a closed shadow root is retargeted to the host, and
 * `composedPath()` deliberately hides closed internals — so "is this ours" is the host as
 * target, and "is it the POPOVER's" is the shadow root's own `activeElement`.
 *
 * ONLY AN OPEN POPOVER OWNS ITS KEYS. The listener used to stand down for every key targeted
 * at the host. But closing a popover hands focus to the dock, which is also inside the host —
 * so after the first Esc closed a popover, every later Esc was "ours", was ignored, and the
 * mode could never be disarmed from the keyboard again. The dock has no Esc of its own; the
 * ladder below is its Esc.
 */

/** A resize is re-clamped once, when it stops, not on every event of it. */
const RESIZE_SETTLE_MS = 150

const FACTORIES: Record<Mode, ModeFactory> = {
  pick: createPickMode,
  region: createRegionMode,
}

export interface CaptureControllerInit {
  onSubmit(submission: CaptureSubmission): void
  onToast(message: string): void
  /**
   * The armed mode changed ON THE PAGE — Esc down the ladder, the dock's ✕, a dock mode
   * switch. The panel's mode row is a mirror of this, and it cannot mirror what it is not told.
   */
  onArmed?(mode: Mode | null): void
  /** Shared with the DevTools witness, which takes its shots without arming a mode. */
  pixels: PixelService
}

export interface CaptureController {
  arm(mode?: Mode): void
  disarm(): void
  destroy(): void
  isArmed(): boolean
  armedMode(): Mode | null
}

export function createCaptureController(init: CaptureControllerInit): CaptureController {
  const host: OverlayHost = createOverlayHost()
  // The service curtains this element's layers for every shot it takes — a picker's and the
  // DevTools witness's alike — unless nothing of ours is painted. Handed over the moment
  // the overlay exists, so no crop can ever contain the overlay that framed it.
  init.pixels.setHost(host.element, () => host.painted())
  // The dock node lives in the shared chrome layer but ships HIDDEN (modeDock.dockVisible):
  // this host also mounts toasts and capture chrome, and none of that may float the dock —
  // it is on screen IFF a mode is armed, and `dock.setArmed` (arm/disarm below, nowhere
  // else) is the only thing that changes that.
  const dock = createModeDock({ onArm: (mode) => arm(mode), onDisarm: () => disarm() })
  host.layers.chrome.append(dock.node)
  mountToasts(host.layers.toast)

  const hit = el('div', 'hit')
  let armedMode: Mode | null = null
  let handlers: ModeHandlers | null = null

  /** Hit test THROUGH our own layer. The toggle is the whole trick. */
  const under = (x: number, y: number): Element | null => {
    hit.style.pointerEvents = 'none'
    const found = document.elementFromPoint(x, y)
    hit.style.pointerEvents = 'auto'
    return found === null || host.element.contains(found) ? null : found
  }

  const ctx: ModeContext = {
    host,
    under,
    toast: (message) => init.onToast(message),
    dismissToast,
    submit: (submission) => init.onSubmit(submission),
    finish() {
      clear(host.layers.popover)
      dock.focusArmed()
    },
    switchTo(mode) {
      clear(host.layers.popover)
      clear(host.layers.select)
      arm(mode)
    },
    pixels: init.pixels,
    viewport: () => ({ w: window.innerWidth, h: window.innerHeight }),
    env: () => ({
      dpr: window.devicePixelRatio,
      zoom: window.outerWidth > 0 ? window.innerWidth / window.outerWidth : 1,
      scroll: { x: window.scrollX, y: window.scrollY },
    }),
  }

  const stop = (event: Event): void => {
    event.preventDefault()
    event.stopImmediatePropagation()
  }

  // SHIFT AND THE LENS KEY (heldKeys.ts), for a mode that asks by implementing `onHeld`.
  let held: Held = HELD_NONE
  const setHeld = (next: Held): void => {
    if (next === held || handlers?.onHeld === undefined) return
    held = next
    handlers.onHeld(held)
  }
  /** Returns true when the key was the lens key and must not reach the page. */
  const hold = (event: HeldEvent): boolean => {
    const step = reduceHeld(held, event)
    setHeld(step.held)
    return step.consume
  }
  /** Focus in a text field — ours first, then the page's, through any open shadow roots. */
  const typing = (): boolean => {
    if (isEditable(host.root.activeElement)) return true
    let active = document.activeElement
    while (active?.shadowRoot?.activeElement != null) active = active.shadowRoot.activeElement
    return isEditable(active as HTMLElement | null)
  }
  // A Shift left "down" by Cmd-Tab is cleared here, and heals on the next pointer event anyway.
  const onBlur = (): void => void hold({ type: 'blur' })
  const onHidden = (): void => {
    if (document.visibilityState === 'hidden') onBlur()
  }
  // A resize can leave an open popover off screen. Re-clamped once it settles, moved or not.
  let resizeTimer = 0
  const onResize = (): void => {
    window.clearTimeout(resizeTimer)
    resizeTimer = window.setTimeout(() => {
      const open = host.layers.popover.firstElementChild
      if (open !== null) reclampPopover(open as HTMLElement)
    }, RESIZE_SETTLE_MS)
  }

  hit.addEventListener('pointerdown', (event) => {
    stop(event)
    hold({ type: 'pointer', shiftKey: event.shiftKey })
    handlers?.onPointerDown?.(event)
  })
  hit.addEventListener('pointermove', (event) => {
    hold({ type: 'pointer', shiftKey: event.shiftKey })
    handlers?.onPointerMove?.(event)
  })
  hit.addEventListener('pointerup', (event) => {
    stop(event)
    handlers?.onPointerUp?.(event)
  })
  hit.addEventListener('click', (event) => {
    stop(event)
    handlers?.onClick?.(event)
  })

  const onKey = (event: KeyboardEvent): void => {
    if (armedMode === null) return
    // Held keys are read BEFORE the popover's exemption: Shift and Z work with focus in it.
    if (handlers?.onHeld !== undefined && (event.type === 'keydown' || event.type === 'keyup')) {
      const consumed = hold({
        type: event.type,
        key: event.key,
        repeat: event.repeat,
        modified: event.metaKey || event.ctrlKey || event.altKey,
        editable: typing(),
      })
      if (consumed) {
        stop(event)
        return
      }
    }
    // Inside an open popover the shell owns Esc and Enter (popoverShell.ts).
    if (event.target === host.element && host.layers.popover.contains(host.root.activeElement)) return
    // The ladder, one rung per press (§10.1). The mode answers first — it owns levels 5 to 2
    // — and only when it declines does the controller take level 1 and disarm.
    if (handlers?.onKey?.(event) === true) {
      stop(event)
      return
    }
    if (event.type !== 'keydown' || event.key !== 'Escape') return
    stop(event)
    disarm()
  }

  function arm(mode: Mode = 'pick'): void {
    // A mode with no factory is IGNORED, not thrown on: the arm arrives as a message, and a
    // sender older than this build can still name a mode it has since dropped.
    if (!isMode(mode) || armedMode === mode) return
    handlers?.exit()
    clear(host.layers.popover)
    held = HELD_NONE
    handlers = FACTORIES[mode](ctx)
    if (armedMode === null) {
      host.layers.hit.append(hit)
      document.addEventListener('keydown', onKey, true)
      document.addEventListener('keyup', onKey, true)
      window.addEventListener('blur', onBlur)
      document.addEventListener('visibilitychange', onHidden)
      window.addEventListener('resize', onResize, { passive: true })
    }
    armedMode = mode
    dock.setArmed(mode)
    init.onArmed?.(mode)
  }

  function disarm(): void {
    if (armedMode === null) return
    handlers?.exit()
    handlers = null
    armedMode = null
    clear(host.layers.popover)
    clear(host.layers.hit)
    dock.setArmed(null)
    init.onArmed?.(null)
    // Level 0 of the ladder is "we are not listening". The handlers are REMOVED rather than
    // made to return early, so the customer's own Escape handler keeps working.
    document.removeEventListener('keydown', onKey, true)
    document.removeEventListener('keyup', onKey, true)
    window.removeEventListener('blur', onBlur)
    document.removeEventListener('visibilitychange', onHidden)
    window.removeEventListener('resize', onResize)
    window.clearTimeout(resizeTimer)
  }

  return {
    arm,
    disarm,
    isArmed: () => armedMode !== null,
    armedMode: () => armedMode,
    destroy() {
      disarm()
      init.pixels.setHost(null)
      host.destroy()
    },
  }
}
