import type { ScrollOffset } from '../types/target'

/**
 * The Start/Capture pixel comparison, as pure arithmetic over two downscaled samples.
 *
 * The instrument has to survive two opposite failure modes, and the numbers below are chosen
 * against both:
 *
 * - **Miss a real change** and the panel says "nothing changed" about a page that visibly did.
 *   That is the silent miss this whole witness exists to close: a `+`-button rule and an edit
 *   inside an unreadable sheet are both invisible to the CSSOM diff, and a repaint-only change
 *   (colour, background, opacity, box-shadow) is invisible to the geometry witness as well.
 * - **Fire on nothing** and the warning becomes noise a designer learns to click past, at
 *   which point it protects nobody. A blinking text caret, subpixel antialiasing that shifts
 *   when a font finishes loading, and PNG-to-canvas rounding must all read as "no change".
 *
 * THE NUMBERS.
 *
 * - `SAMPLE_EDGE = 320`. The comparison runs on a box-filtered downscale of the viewport, not
 *   the full frame. A 1440×900 viewport becomes 320×200 = 64,000 samples, which is a fraction
 *   of a millisecond to compare, and the downscale itself averages away the sub-pixel noise
 *   that dominates a naive full-resolution diff. It costs the ability to see a change smaller
 *   than ~4.5 CSS px across — and nothing that small is a CSS edit a designer wants credited.
 * - `CHANNEL_DELTA = 12` (of 255, ~4.7%). Per channel, not on luma, because two colours can
 *   share a luma and differ completely in hue — a red→green swap at equal brightness is a real
 *   change and a luma diff scores it zero. Canvas resampling noise on identical frames stays
 *   under ~3; the smallest deliberate colour edit anyone makes (a grey ramp step, #333→#3a3a3a)
 *   clears 12 comfortably.
 * - `MIN_CHANGED_SAMPLES = 12` **and** `CHANGED_FRACTION = 0.0005`, both required. The floor
 *   kills the caret: on a 1440×900 viewport one sample is ~4.5 CSS px across, so a 2×16 CSS px
 *   caret covers at most four samples even counting bleed, and four is under twelve. The
 *   fraction is what actually binds on a normal frame — 0.05% of a 320×200 grid is 32 samples,
 *   about a 25×25 CSS px square. Below that we do not speak. A recoloured button (120×36 CSS
 *   px, ~210 samples) or a 200×20 run of text (~190 samples) clears it several times over.
 *
 * WHY THE BAR SITS LOW RATHER THAN HIGH. The two errors are not symmetric. This witness is
 * consulted ONLY when the CSSOM diff came back empty, and its verdict is a sentence that says
 * "the page looks different, go capture a region" — so a false positive costs the designer one
 * paragraph they can ignore, while a false negative is the product confidently telling them
 * nothing changed about a page that visibly did. Given that trade, the threshold leans
 * sensitive, and the copy says "check" rather than "we missed something" to earn it.
 *
 * WHAT IT STILL CANNOT SEE, stated so nobody over-reads a clean result: a change under roughly
 * 25×25 CSS px — recolouring one small icon, nudging a single glyph — is below the floor.
 */

export interface ViewportSample {
  w: number
  h: number
  /** RGB triples, row-major, `w * h * 3` long. Alpha is dropped — a screenshot is opaque. */
  rgb: Uint8ClampedArray
  /** Document scroll when the shot was taken. Two shots at different offsets are not comparable. */
  scroll: ScrollOffset
}

export const SAMPLE_EDGE = 320
export const CHANNEL_DELTA = 12
export const MIN_CHANGED_SAMPLES = 12
export const CHANGED_FRACTION = 0.0005

export interface PixelComparison {
  /** False when the two shots cannot be held against each other. `reason` says why. */
  comparable: boolean
  moved: boolean
  changed: number
  total: number
  fraction: number
  reason: string | null
}

const NOT_COMPARABLE = (reason: string): PixelComparison => ({
  comparable: false,
  moved: false,
  changed: 0,
  total: 0,
  fraction: 0,
  reason,
})

/**
 * WHY SCROLL DISQUALIFIES THE COMPARISON. The geometry witness samples boxes in DOCUMENT
 * coordinates precisely so a designer can scroll between Start and Capture. A screenshot has
 * no such luxury: scrolled by one line, every pixel in the viewport differs and the witness
 * would shout "the page changed" on every capture that involved scrolling — which is most of
 * them. So a scrolled pair is refused outright and the geometry witness answers instead. This
 * is the pixel witness's real-world limitation and it is stated rather than papered over.
 */
export function comparePixels(
  before: ViewportSample | null,
  after: ViewportSample | null,
): PixelComparison {
  if (before === null || after === null) return NOT_COMPARABLE('no screenshot was taken')
  if (before.scroll.x !== after.scroll.x || before.scroll.y !== after.scroll.y) {
    return NOT_COMPARABLE('the page scrolled between the baseline and this capture')
  }
  if (before.w !== after.w || before.h !== after.h) {
    return NOT_COMPARABLE('the viewport was resized between the baseline and this capture')
  }
  const total = before.w * before.h
  if (total === 0) return NOT_COMPARABLE('the screenshot was empty')

  let changed = 0
  for (let i = 0; i < total; i++) {
    const o = i * 3
    if (
      Math.abs(before.rgb[o] - after.rgb[o]) > CHANNEL_DELTA ||
      Math.abs(before.rgb[o + 1] - after.rgb[o + 1]) > CHANNEL_DELTA ||
      Math.abs(before.rgb[o + 2] - after.rgb[o + 2]) > CHANNEL_DELTA
    ) {
      changed++
    }
  }
  const fraction = changed / total
  return {
    comparable: true,
    moved: changed >= MIN_CHANGED_SAMPLES && fraction >= CHANGED_FRACTION,
    changed,
    total,
    fraction,
    reason: null,
  }
}
