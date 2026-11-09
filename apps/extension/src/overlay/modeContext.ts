import type { AreaEnv, MeasureSubmission, RegionSubmission } from '../capture/areaEntry'
import type { Held } from './heldKeys'
import type { Mode } from './modeDock'
import type { OverlayHost } from './overlayHost'
import type { PickSubmission } from '../capture/pickEntry'
import type { PixelService } from '../capture/pixelService'

/**
 * The contract between the one overlay and its modes.
 *
 * There is ONE overlay host, one hit layer, one dock and one key listener, and every mode is
 * a set of handlers over them. The alternative — a controller per mode — means a shadow root
 * each fighting over `documentElement`, an Esc ladder each, and that many chances for the hit
 * layer to be left armed over a customer's page.
 *
 * `CaptureSubmission` has three members and `Mode` two, on purpose: a measurement is made
 * inside Pick (a Shift-click) and still goes out as `mode: 'measure'`.
 */

export type CaptureSubmission =
  | { mode: 'pick'; pick: PickSubmission }
  | { mode: 'measure'; measure: MeasureSubmission }
  | { mode: 'region'; region: RegionSubmission }

export interface ModeContext {
  host: OverlayHost
  /**
   * Hit test THROUGH our own hit layer, which otherwise absorbs everything. Returns null for
   * our own chrome, so a mode never picks its own popover.
   */
  under(x: number, y: number): Element | null
  toast(message: string): void
  /** Take a toast down early, if it is still the one showing — a refusal whose state is gone. */
  dismissToast(message: string): void
  submit(submission: CaptureSubmission): void
  /** Close the popover, drop transient state, hand focus back to the dock. Stays armed. */
  finish(): void
  /**
   * Hand this pick to another mode. Exists for the degradation rescues: when the picker
   * cannot see inside an element (canvas, a closed shadow root, a cross-origin iframe, an
   * unreadable stylesheet) the popover offers "Draw a region", and that button has to
   * actually arm Region. It used to raise a toast saying Region was not built.
   */
  switchTo(mode: Mode): void
  /** dpr/zoom/scroll at THIS moment — a designer may zoom between two marks. */
  env(): AreaEnv
  /**
   * The tab bitmap: crops for Pick and Region, the still for Pick's lens. Shared, because it
   * is also what hides the overlay before a shot — each mode hiding the overlay its own way
   * is that many chances to leave it hidden.
   */
  pixels: PixelService
  /** Viewport size in CSS pixels. Needed to place a CSS rect on a device-pixel bitmap. */
  viewport(): { w: number; h: number }
}

export interface ModeHandlers {
  onPointerMove?(event: PointerEvent): void
  onPointerDown?(event: PointerEvent): void
  onPointerUp?(event: PointerEvent): void
  onClick?(event: MouseEvent): void
  /**
   * The Esc ladder (§10.1), one rung per press. Return true when this mode consumed the key;
   * the controller only disarms when every mode above it said false.
   */
  onKey?(event: KeyboardEvent): boolean
  /**
   * Shift or the lens key went down or up (`heldKeys.ts`). A mode that implements this gets
   * the two keys tracked for it — wherever focus is, our own popover included — and the lens
   * key kept from the page. Only Pick does.
   */
  onHeld?(held: Held): void
  /** Tear down: revert previews, clear layers. Always safe to call twice. */
  exit(): void
}

export type ModeFactory = (ctx: ModeContext) => ModeHandlers

export type { Mode }
