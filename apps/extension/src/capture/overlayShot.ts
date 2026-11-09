import { cleanShot } from './cleanShot'
import type { ShotQueue } from './shotQueue'
import type { ViewportShot } from '../types/messages'

/**
 * ONE SHOT, FOR EVERY CONSUMER: raise the curtain over our overlay, let it paint, photograph
 * the tab, lower the curtain — queued, so no two ever interleave. Pick and region crops, the
 * lens and the DevTools witness all take exactly this path (`pixelService.ts` says why the
 * curtain is an attribute on the host and not a style).
 *
 * No DOM beyond two attribute calls on whatever `host` returns, so the rules that matter are
 * pinned in Node: the curtain always comes down, a witness shot is never dropped, and the
 * curtain is not raised over nothing.
 */

/** The attribute the curtain rule keys on. Pinned against the sheet by overlayChrome.test.ts. */
export const SHOT_ATTRIBUTE = 'data-shot'

export interface CurtainHost {
  setAttribute(name: string, value: string): void
  removeAttribute(name: string): void
}

export interface OverlayShotDeps {
  queue: ShotQueue
  host(): CurtainHost | null
  /** Is anything of ours on screen right now? Asked at the shot's turn, not when it was queued. */
  painted(): boolean
  /** One animation frame. */
  frame(): Promise<void>
  /** The capture itself. Must always settle (`settledShot`). */
  capture(): Promise<ViewportShot>
}

/**
 * `wanted` makes a shot droppable — a superseded crop, a lens after Z is released — and a
 * dropped shot resolves null without touching the curtain. A shot with no `wanted` is always
 * taken: the DevTools flush on deactivate is one, and it must not be lost.
 */
export function createOverlayShot(deps: OverlayShotDeps): (wanted?: () => boolean) => Promise<ViewportShot | null> {
  return (wanted) =>
    deps.queue.run((stamp) => {
      const host = deps.host()
      let raised = false
      return cleanShot({
        hide: () => {
          // NOT RAISED OVER NOTHING. A DevTools recording usually has none of our layers
          // painted — no picker is armed, the last toast has gone — and then there is nothing
          // to hide: no blink, and no frames to wait for.
          raised = host !== null && deps.painted()
          if (raised) host?.setAttribute(SHOT_ATTRIBUTE, '')
        },
        show: () => {
          if (raised) host?.removeAttribute(SHOT_ATTRIBUTE)
        },
        // TWO frames. One rAF is the frame the curtain is styled in, not a frame it has been
        // painted in — and an unpainted curtain is our chrome in the picture.
        yieldFrame: () => (raised ? deps.frame().then(deps.frame) : Promise.resolve()),
        shoot: () => {
          stamp()
          return deps.capture()
        },
      })
    }, wanted)
}
