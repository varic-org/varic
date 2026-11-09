// KEEP IN SYNC with the backend's ninja schemas for the extension ingest endpoint
// (services/backend/devtools/schemas/extension.py — the `TargetPacket` family).
// Hand-mirrored on purpose, the same way packages/shared/src/types.ts mirrors the ops API:
// this package is standalone (not an npm workspace member) and a service worker must not
// drag a peer dependency in just to own a type.
//
// Rule for every type in this file: the ENVELOPE is closed, the PAYLOADS are open.
// Unknown keys are carried through, never rejected.

/** Everything geometric in the packet is in CSS pixels. See `Environment.units`. */
export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

export interface ScrollOffset {
  x: number
  y: number
}

export type Confidence = 'low' | 'medium' | 'high'

/**
 * Ranked selectors. The backend must not assume any one of them resolves.
 * `css` is what the picker computed against THIS build of the page.
 * `css_stable` is built only from id / data-* / aria — the one worth trying against a
 * DIFFERENT build. If a stable one cannot be built the key is ABSENT; never an empty
 * string, which reads like a selector that matched nothing.
 */
export interface Selectors {
  css: string
  css_stable?: string
  xpath?: string
  aria?: { role?: string; name?: string }
}

/**
 * Where the element came from in the customer's source, when the page will say.
 * React dev builds expose `_debugSource` on the fiber; production builds do not — so this
 * is absent far more often than it is present. It is kept anyway: when present it collapses
 * the resolver from "search the repo" to "confirm a hypothesis". Branch on its presence.
 */
export interface FrameworkHint {
  react_component_hint?: string
  source?: string
  file?: string
  line?: number
  confidence: Confidence
}

export interface TargetIdentity {
  tag: string
  id: string
  classes: string[]
  attributes: Record<string, string>
  framework?: FrameworkHint
}

export interface TargetText {
  own: string
  full: string
  normalized: string
  /** True when `full` hit the byte cap. Every cap is surfaced — a silent truncation is
   * under-estimated rather than unknown. */
  truncated: boolean
}

export interface TargetGeometry {
  rect: Rect
  scroll: ScrollOffset
  in_viewport: boolean
}

/**
 * One authored CSS rule that matched the element.
 *
 * `readable: false` is MANDATORY on a cross-origin sheet, not cosmetic.
 * `document.styleSheets[i].cssRules` throws SecurityError for a cross-origin sheet without
 * CORS. Without an explicit marker, "no rule matched" and "I was not allowed to look" are
 * indistinguishable — the single most likely source of a confidently-wrong diff.
 */
export type MatchedRule =
  | {
      sheet: string
      readable: true
      selector: string
      /** [id, class, type] — CSS specificity, as captured. */
      specificity: [number, number, number]
      /** AUTHORED declarations. Deliberately alongside `TargetPacket.computed`, which holds
       * the RESOLVED ones: the resolver has to find `p-7` in source, not `28px`. */
      declarations: Record<string, string>
    }
  | {
      sheet: string
      readable: false
      reason: 'cross_origin' | 'disabled' | 'unknown'
    }

export interface AncestorSummary {
  tag: string
  classes: string[]
  data: Record<string, string>
}

export interface SiblingSummary {
  index: number
  count: number
  same_shape: boolean
}

/**
 * The ONE element representation every capture mode reuses. Twelve modes x one target type
 * is extensible; twelve modes x twelve target types is twelve places to fix when the
 * resolver learns something.
 *
 * Targets live in a TOP-LEVEL MAP on the packet and are referenced by id from entries, so
 * an element that was both hand-picked and DevTools-affected is ONE object, not two.
 */
export interface TargetPacket {
  target_id: string
  selectors: Selectors
  identity: TargetIdentity
  text: TargetText
  geometry: TargetGeometry
  /** RESOLVED values — what the designer actually saw. */
  computed: Record<string, string>
  /** AUTHORED rules — what the code says. Both are needed; see MatchedRule. */
  matched_rules: MatchedRule[]
  ancestors: AncestorSummary[]
  siblings: SiblingSummary
  crop_asset_id?: string
}

/** A TargetPacket before it has been interned into the packet's map and given its id. */
export type TargetCapture = Omit<TargetPacket, 'target_id'>
