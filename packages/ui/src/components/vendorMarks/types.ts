// The shape of one vendor's mark. A REACT-FREE LEAF, and every field on it is checked by
// `apps/frontend/test/vendor_marks.test.mjs` — that test is what lets a new mark ship
// without a design review.

export interface VendorTint {
  light: string
  dark: string
}

export interface VendorMarkDef {
  /**
   * The vendor's key, and it IS the catalog card's id — one key, so nothing anywhere maps
   * an integration to a logo. Where the backend names an integration, this is the backend's
   * word for it (`services/backend/agentbuilder/integrations/registry.py`).
   */
  id: string
  /**
   * The single mono `d`, character-identical to the archival SVG at
   * `packages/ui/src/assets/brand/vendor/<id>.svg`, on a `0 0 24 24` viewBox. One path,
   * filled with `currentColor`: no strokes, no `<image>`, no `data:` URI, no second colour.
   * A logo is not allowed to bring its own palette into a themed UI.
   */
  path: string
  /**
   * The brand colour, per mode — NOT a `quad()` token.
   *
   * A vendor's colour is its identity, not our palette: the same reason `PersonaMark`
   * holds each persona's gradient in the component, and the reason `info.*` uses
   * `fixed(light, dark)`. Slack is Slack's purple in the classic palette and in iris.
   *
   * ABSENT MEANS ACHROMATIC, not "no colour available". GitHub's and Anthropic's marks are
   * ink by design, so they promote to `fg.default` — still a promotion, and honest, because
   * that is what the mark actually is.
   */
  tint?: VendorTint
  /**
   * The vendor's FULL-COLOUR artwork, drawn instead of `path` whenever the mark is in colour
   * (tone `brand`); `path` stays for grey and ink. The exception to "one path, no second
   * colour", for a logo whose identity IS its colours: Slack's four (maintainer, 2026-12-15).
   * Paths and fills are the vendor's own, held to `assets/brand/vendor/<id>.color.svg` by
   * `vendor_marks.test.mjs`.
   */
  color?: { viewBox: string; paths: { fill: string; d: string }[] }
  /** The vendor's own brand page the artwork came from. Never a logo aggregator. */
  source: string
  /** ISO date the artwork was retrieved, so a stale mark can be dated. */
  retrieved: string
}
