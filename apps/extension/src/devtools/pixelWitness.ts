import { compareGeometry } from './geometryWitness'
import { comparePixels } from './pixelDiff'
import type { GeometryComparison, GeometrySample } from './geometryWitness'
import type { PixelComparison, ViewportSample } from './pixelDiff'

/**
 * §2's 1c mitigation, now built rather than declared: a viewport screenshot at Start, another
 * at Capture, compared.
 *
 * WHAT IT CLOSES. Two routes carry a real CSS change past both diffs. A rule created with
 * DevTools' **+ (New Style Rule)** button lands in Chrome's synthetic inspector stylesheet,
 * which is not enumerable in `document.styleSheets`. An edit inside one of the 31% of
 * production stylesheets we are not allowed to read is equally invisible. In both cases the
 * page visibly changes and the CSSOM diff is empty, so the naive answer is "nothing changed" —
 * about a page that plainly did.
 *
 * WHAT IT CLOSES THAT GEOMETRY COULD NOT, and this is the part that was a documented silent
 * miss: a change that repaints without moving a box. `color`, `background-color`,
 * `border-color`, `opacity`, `box-shadow` on a fixed-size element are invisible to element
 * geometry and obvious to a screenshot.
 *
 * THE TWO ARE COMPOSED, NOT CHOSEN BETWEEN. They fail in different directions and neither
 * dominates. The pixel witness sees only the VISIBLE VIEWPORT and refuses a comparison across
 * a scroll (see `pixelDiff.ts`); the geometry witness samples the whole document in document
 * coordinates and survives scrolling. So `moved` is the union of the two, `method` names the
 * strongest instrument that actually answered, and `blind_to` is the intersection of what they
 * could not see. A designer who scrolls between Start and Capture still gets the geometry
 * answer, correctly labelled as the weaker one.
 */

export type WitnessMethod = 'pixels' | 'geometry' | 'none'

export interface WitnessSample {
  geometry: GeometrySample
  /** Null when a screenshot could not be taken — activeTab lapsed, chrome:// page, etc. */
  pixels: ViewportSample | null
}

export interface PixelWitness {
  /** The strongest instrument that produced an answer. */
  method: WitnessMethod
  /** True when EITHER instrument saw the page change. */
  moved: boolean
  /** Elements whose box moved. Meaningful under geometry; kept under pixels as context. */
  moved_count: number
  compared: number
  dom_changed: boolean
  pixels: PixelComparison
  /** Why pixels did not answer. Null when they did. */
  bitmap_unavailable_reason: string | null
  /** What the instruments that ran still cannot see. Carried into the packet. */
  blind_to: string[]
}

/**
 * What a geometry-only reading misses. This list ships ONLY when the pixel witness could not
 * answer — with a screenshot in hand, every one of these is visible, and a caveat that is no
 * longer true is worse than no caveat because it teaches people to skip the list.
 */
export const GEOMETRY_BLIND_SPOTS = [
  'color',
  'background-color',
  'border-color',
  'opacity',
  'box-shadow',
  'text-decoration',
  'any change that repaints without moving or resizing a box',
]

/**
 * What remains undetectable WITH the pixel witness live. Note the shape of it: these are
 * failures of IDENTIFICATION, not of detection. We can see that the page changed; we cannot
 * always say which rule did it.
 */
export const PIXEL_BLIND_SPOTS = [
  'which rule changed, when the change was made in a stylesheet we may not read',
  "the identity of a rule created with DevTools' + button",
]

export function witness(before: WitnessSample, after: WitnessSample): PixelWitness {
  const geometry: GeometryComparison = compareGeometry(before.geometry, after.geometry)
  const pixels = comparePixels(before.pixels, after.pixels)
  const geometryMoved = geometry.moved > 0 || geometry.dom_changed
  return {
    method: pixels.comparable ? 'pixels' : geometry.compared > 0 || geometry.dom_changed ? 'geometry' : 'none',
    moved: pixels.moved || geometryMoved,
    moved_count: geometry.moved,
    compared: geometry.compared,
    dom_changed: geometry.dom_changed,
    pixels,
    bitmap_unavailable_reason: pixels.comparable ? null : pixels.reason,
    blind_to: pixels.comparable ? PIXEL_BLIND_SPOTS : GEOMETRY_BLIND_SPOTS,
  }
}

/**
 * The banner copy (spec §9.6). It says what was seen, with which instrument, what cannot
 * explain it, and — because §2 item 3 is "degrade into a tool that exists" — what to do
 * instead. It never claims a pixel diff it did not perform.
 */
export function invisibleRouteWarning(w: PixelWitness): string {
  const seen =
    w.method === 'pixels'
      ? 'The page looks different from your baseline'
      : w.dom_changed
        ? 'The page changed shape between your baseline and this capture'
        : `${w.moved_count} element${w.moved_count === 1 ? '' : 's'} moved between your baseline and this capture`
  return (
    `${seen}, but no stylesheet or inline style explains it. A rule you created with ` +
    "DevTools' + button lands in a stylesheet we cannot see, and so does anything you changed " +
    'in a stylesheet this page will not let us read. Capture a region over what you changed ' +
    'and describe it, and it will still reach the pull request.'
  )
}

/**
 * The caveat that must ride WITH the warning. Both instruments fire on anything else that
 * changed — an animation, a carousel, an image finishing loading — so the verdict means
 * "check", never "we definitely missed something".
 */
export const GEOMETRY_FALSE_POSITIVE_NOTE =
  'Anything else that changes on its own — a carousel, an animation, an image finishing ' +
  'loading — sets this off too, so it means "check", not "we definitely missed something".'
