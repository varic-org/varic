import type { ViewportShot } from '../types/messages'

/**
 * A screenshot of the page WITHOUT our own overlay in it.
 *
 * `captureVisibleTab` photographs the composited tab, and our shadow root is part of that
 * composite. Left alone, a region crop would contain the pink selection rectangle the designer
 * drew around the thing they wanted a picture of, and the Start/Capture pixel witness would
 * compare two frames whose difference includes our own hint pill appearing. So the overlay is
 * hidden for exactly the duration of the shot — HOW is the caller's (`overlayShot.ts`): a
 * curtain over the layers inside the shadow root, the same for every shot there is.
 *
 * The `finally` is the whole point: if the shot rejects, or the worker never answers, the
 * overlay must come back. An overlay left hidden is an armed capture mode the designer can no
 * longer see, on somebody else's page.
 */
export interface CleanShotDeps {
  hide(): void
  show(): void
  /** Give the compositor a frame to actually paint the hidden state before the shot. */
  yieldFrame(): Promise<void>
  shoot(): Promise<ViewportShot>
}

export async function cleanShot(deps: CleanShotDeps): Promise<ViewportShot> {
  deps.hide()
  try {
    await deps.yieldFrame()
    return await deps.shoot()
  } finally {
    deps.show()
  }
}
