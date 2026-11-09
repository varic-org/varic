/**
 * THE FALLBACK FOR THE ONE THING WE CANNOT SEE.
 *
 * Spike 1c: a rule created with DevTools' **+ (New Style Rule)** button lands in Chrome's
 * synthetic inspector stylesheet, which is NOT enumerable in `document.styleSheets`. It
 * applies — the page visibly changes — and it is in neither diff. A silent miss.
 *
 * Plan §2's mitigation is a viewport screenshot at Start and at Capture, pixel-diffed. **This
 * build cannot take one**: a bitmap needs `activeTab`/`tabs` and the manifest requests neither
 * (`capture/bitmapSource.ts` is the standing seam for exactly that hole, and `pixelWitness.ts`
 * routes through it). So this is the strongest signal available for free instead: element
 * geometry, in DOCUMENT coordinates, sampled at Start and compared at Capture.
 *
 * WHAT IT CATCHES: any change — through any route, readable sheet or not — that moves or
 * resizes something. That is most spacing and layout edits, which is most of what this feature
 * is for, and it also covers edits inside the 31% of sheets we are not allowed to read.
 *
 * WHAT IT DOES NOT CATCH, stated plainly because a half-honest detector is worse than none:
 * a change that alters no box. `color`, `background`, `border-color`, `opacity`, `box-shadow`,
 * `font-weight` on a fixed-size box — all invisible here. A screenshot diff would see every one
 * of them. This is a strictly weaker instrument and the copy must not imply otherwise.
 *
 * WHAT IT FALSELY REPORTS: anything else that moved. A carousel, a CSS animation, a lazy image
 * landing, the page's own JS. So a movement report is only ever used to say "we may have missed
 * something, here is what to do about it" — never to synthesise a change entry.
 */

export interface GeometrySample {
  /** Document coordinates: viewport rects shift with scroll and the designer WILL scroll. */
  boxes: Int32Array
  count: number
  /** True when the walk stopped at the cap — the comparison covers a prefix of the page. */
  truncated: boolean
}

/**
 * Elements sampled. `querySelectorAll('*')` plus a rect read is one forced layout and then
 * cached reads; at 4,489 elements (linear.app, the widest in the measured set) the inline
 * sweep it rides beside costs 2.7ms. 5,000 keeps it in that neighbourhood on a page that is
 * pathological rather than merely large.
 */
export const GEOMETRY_SAMPLE_CAP = 5000

/** Sub-pixel jitter is not movement. Rects are rounded to whole CSS pixels before comparing. */
function round(value: number): number {
  return Math.round(value)
}

export function sampleGeometry(doc: Document = document, view: Window = window): GeometrySample {
  const all = doc.querySelectorAll('*')
  const count = Math.min(all.length, GEOMETRY_SAMPLE_CAP)
  const boxes = new Int32Array(count * 4)
  for (let i = 0; i < count; i++) {
    const box = all[i].getBoundingClientRect()
    boxes[i * 4] = round(box.left + view.scrollX)
    boxes[i * 4 + 1] = round(box.top + view.scrollY)
    boxes[i * 4 + 2] = round(box.width)
    boxes[i * 4 + 3] = round(box.height)
  }
  return { boxes, count, truncated: all.length > count }
}

export interface GeometryComparison {
  moved: number
  compared: number
  /** The element count changed between the two sweeps — the DOM itself moved under us. */
  dom_changed: boolean
}

export function compareGeometry(before: GeometrySample, after: GeometrySample): GeometryComparison {
  const compared = Math.min(before.count, after.count)
  let moved = 0
  for (let i = 0; i < compared; i++) {
    const o = i * 4
    if (
      before.boxes[o] !== after.boxes[o] ||
      before.boxes[o + 1] !== after.boxes[o + 1] ||
      before.boxes[o + 2] !== after.boxes[o + 2] ||
      before.boxes[o + 3] !== after.boxes[o + 3]
    ) {
      moved++
    }
  }
  return { moved, compared, dom_changed: before.count !== after.count }
}
