import { readabilityOf } from './readabilityReport'
import { sampleGeometry } from './geometryWitness'
import { snapshotInline } from './inlineSnapshot'
import { snapshotSheets } from './sheetSnapshot'
import type { GeometrySample } from './geometryWitness'
import type { InlineSweep } from './inlineSnapshot'
import type { ReadabilityReport } from './readabilityReport'
import type { SheetSnapshot } from './sheetSnapshot'
import type { ViewportSample } from './pixelDiff'

/**
 * The Start baseline: three sweeps, one object, taken once.
 *
 * MEASURED COST, not estimated (`docs/CHROME_EXTENSION_SPIKE_RESULTS.md` §B):
 *
 * | | github.com, 1x | 4x CPU | 6x CPU |
 * |---|---|---|---|
 * | stylesheets | 107.6ms total | 300.2ms | — |
 * | inline attributes | ~1.7ms | 1.7ms | — |
 * | whole baseline | **107.6ms** | **375.7ms** | **782.6ms** |
 *
 * Blocking confirmed by rAF starvation, not asserted: the sweep measures 107.6ms and the frame
 * gap is 107.6ms. So §6.6's "Start is nearly free" is true of the inline half and false of the
 * stylesheet half, at a ratio of about 200:1, and the cost scales with DECLARATION COUNT rather
 * than page weight — github.com is 20x MDN's element count but 88x its declarations.
 *
 * Which is why this function is async and takes a `yieldFrame`. **A pending state before the
 * sweep is required, not optional.** 780ms of frozen page behind a button that already said
 * "taking a baseline" reads as a slow click; the same 780ms with no explanation attached reads
 * as a broken page — and the whole reason the cost is acceptable at all is that it is paid once,
 * on an explicit press, with no gesture pending.
 */

export const PENDING_MESSAGE = 'Taking a baseline of this page…'
export const CAPTURE_PENDING_MESSAGE = 'Reading what changed…'

export interface Baseline {
  sheets: SheetSnapshot
  inline: InlineSweep
  geometry: GeometrySample
  /**
   * The viewport screenshot, downscaled for comparison. Null when one could not be taken —
   * `activeTab` lapsed, a `chrome://` page, a minimised window. Null is a normal outcome and
   * the witness falls back to geometry for it; it is never an error.
   */
  pixels: ViewportSample | null
  readability: ReadabilityReport
  /** Wall clock of the sweep, in ms. Blocked main thread, and the panel may say so. */
  ms: number
  taken_at: number
}

export interface BaselineDeps {
  doc?: Document
  view?: Window
  now?: () => number
  /** Renders the pending state and gives the browser a frame to paint it. */
  yieldFrame?: () => Promise<void>
  /** The pending copy. Capture takes the same sweep and must say what it is doing too. */
  message?: string
  /**
   * Takes the viewport screenshot the pixel witness compares. Injected rather than imported
   * so this module stays testable without a renderer, and so the overlay-hiding dance
   * (`capture/overlayShot.ts`) lives with the overlay rather than here. Returning null is the
   * documented way to say "no bitmap this time".
   */
  shot?: () => Promise<ViewportSample | null>
}

function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    requestAnimationFrame(() => resolve())
  })
}

export async function takeBaseline(
  onPending: (message: string) => void,
  deps: BaselineDeps = {},
): Promise<Baseline> {
  const doc = deps.doc ?? document
  const view = deps.view ?? window
  const now = deps.now ?? (() => Date.now())
  const yieldFrame = deps.yieldFrame ?? nextFrame

  // THE SHOT COMES FIRST, BEFORE THE PENDING TOAST AND OUTSIDE THE TIMED SWEEP.
  //
  // Before the toast, because the toast is ours and the shot is of the page: it used to be
  // raised one frame ahead of the shot, so every witness frame had "Reading what changed…"
  // in it and the pixel verdict compared our own chrome. Hiding it for the shot instead
  // would blink it on every capture; not having raised it yet costs nothing.
  //
  // Outside `ms`, because the shot does not block the page — it is a queued message hop
  // (`capture/shotQueue.ts`), and its wait says nothing about the customer's CSS. `ms` is
  // the sweep: the main thread, frozen, which is what the cost note tells the designer about.
  const pixels = deps.shot === undefined ? null : await deps.shot()

  onPending(deps.message ?? PENDING_MESSAGE)
  // The yield is load-bearing and must stay BEFORE the sweep. Everything below this line
  // blocks the customer's main thread for as long as their CSS is big.
  await yieldFrame()

  const started = now()
  const sheets = snapshotSheets(doc)
  const inline = snapshotInline(doc)
  const geometry = sampleGeometry(doc, view)
  return {
    sheets,
    inline,
    geometry,
    pixels,
    readability: readabilityOf(sheets),
    ms: now() - started,
    taken_at: started,
  }
}

/** The line under the pending state once the sweep is done, when it was slow enough to notice. */
export function costNote(baseline: Baseline): string | null {
  if (baseline.ms < 250) return null
  return (
    `This page has ${baseline.sheets.declaration_count.toLocaleString()} CSS declarations, so ` +
    `the baseline took ${Math.round(baseline.ms)}ms.`
  )
}
