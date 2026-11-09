import type { CaptureController } from '../overlay/captureController'
import { isMode } from '../overlay/modeDock'
import type { Mode } from '../overlay/modeDock'

/**
 * The picker's lifecycle, split out of contentScript.ts when the arm invariant pushed the
 * wiring file over the 500-line ceiling — and split HERE, at this seam, because the rule it
 * carries is the one worth driving from a test: ONE ACTIVE THING AT A TIME — if DevTools is
 * selected, no other picker may read selected. contentScript.ts cannot be imported at all
 * (chrome and window listeners at
 * module scope); this module takes its environment through `init`, so overlayControl.test.ts
 * drives arms and disarms against a fake controller and a hand recording.
 *
 * THE CONTROLLER IS CREATED ON FIRST ARM, not on injection or on disarm: an extension that
 * builds a shadow root — and the mode dock inside it — into every tab the designer opens is
 * an extension that shows up in their performance profile of a page it was never asked to
 * touch. A disarm with no controller has nothing to tear down and must not grow one; the
 * panel sends one on every screen switch, mostly at pages that were never armed.
 */
export interface OverlayControlInit {
  /** Builds the capture controller (shadow host, dock, hit layer). Called on first arm only. */
  controller(): CaptureController
  /**
   * `devtoolsControl.stopIfRecording` — ends any live recording (flush first, then the same
   * discard every stop takes) before an arm may land. The page enforces the invariant here,
   * where both states live, so a stale panel — one whose armed mirror never saw a page-side
   * arm, or an older bundle — can still never produce armed-while-recording.
   */
  stopRecording(): Promise<boolean>
}

export interface OverlayControl {
  /** Arm a mode (default pick), AFTER any recording is over. */
  arm(mode?: Mode): Promise<void>
  /** Tear the mode down — dock included — even when capture chrome stays mounted. */
  disarm(): void
  /** Destroy the overlay outright. The next arm rebuilds it from scratch. */
  close(): void
}

export function createOverlayControl(init: OverlayControlInit): OverlayControl {
  let picker: CaptureController | null = null
  return {
    async arm(mode) {
      // A MODE THIS BUILD CANNOT ARM IS IGNORED WHOLE — before the stop, before the overlay
      // exists. The message can come from a sender older than this page (a panel still
      // offering Draw or Measure, both gone as modes on 2026-10-13), and a mode that will never arm must not end a
      // recording or grow a shadow root on its way to doing nothing.
      if (mode !== undefined && !isMode(mode)) return
      // THE STOP COMES FIRST: no picker ever arms over a live recording.
      await init.stopRecording()
      picker ??= init.controller()
      if (mode === undefined) picker.arm()
      else picker.arm(mode)
    },
    disarm() {
      picker?.disarm()
    },
    close() {
      // `destroy` disarms, releases the pixel service's host reference and removes the
      // element. The handle is dropped too: the next arm rebuilds it, and keeping a
      // destroyed controller would hand that arm a detached shadow root.
      picker?.destroy()
      picker = null
    },
  }
}
