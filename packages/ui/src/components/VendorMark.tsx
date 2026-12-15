import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import { VENDOR_MARKS } from './vendorMarks'

/**
 * VendorMark — one integration's logo, and the rule about when it gets to be in colour.
 *
 * Built on the `PersonaMark` pattern: inline `<svg>`, path data as TS constants, no SVG
 * bundler. There is no svgr and no `?raw` loader in this repo and this is not the change
 * that adds one — a build-step dependency for seven paths is a worse trade than seven
 * constants with a test holding them to their archival originals.
 *
 * COLOUR UNLESS IT FAILED. `tone="brand"` is the vendor's own colour: Browse and the connect
 * forms show it, so one vendor looks the same everywhere (decided 2026-12-15, when Jira was
 * colour in its row and ink in Browse). A connection row passes `markTone`
 * (`IntegrationsTab/credentialState`), which mutes a credential that is not `valid`: a
 * rejected Slack in cheerful Slack purple is the screen being pleased about a failure.
 *
 * NO MARK IS A BORDERED LETTER, never a generic glyph. A plug or a puzzle piece in a logo's
 * slot claims to be a logo and is not; a letter in a box is visibly a placeholder and reads
 * as one. Several catalog entries use it on purpose until their vendor's artwork is sourced.
 *
 * `aria-hidden` by default, because the vendor's name is always the text right next to it.
 */

const Svg = chakra('svg')

export type VendorMarkTone = 'muted' | 'default' | 'brand'

export interface VendorMarkProps {
  /** The vendor key — the same string as the connection's `integration`. */
  id: string
  /** Edge of the alignment box in px. The glyph draws inside it at ~86% (24 in a 28 box):
   *  at the mock's 72% a mark read small beside its name (2026-12-15). Both shapes share
   *  the box, so a mark and a fallback letter align in the same list. */
  size?: number
  tone?: VendorMarkTone
  /** A mark standing without its name needs one. Omitted, the mark is decorative. */
  label?: string
}

export const VendorMark = forwardRef<HTMLDivElement, VendorMarkProps>(
  function VendorMark({ id, size = 28, tone = 'muted', label }, ref) {
    const def = VENDOR_MARKS[id]
    const glyph = Math.round(size * 0.86)
    const decorative = !label

    if (!def) {
      return (
        <chakra.div
          ref={ref}
          w={`${size}px`}
          h={`${size}px`}
          flexShrink={0}
          display="grid"
          placeItems="center"
          borderRadius="6px"
          border="1px solid"
          borderColor="border.subtle"
          color="fg.muted"
          textStyle="h4"
          role={decorative ? undefined : 'img'}
          aria-hidden={decorative || undefined}
          aria-label={label}
        >
          {id.charAt(0).toUpperCase()}
        </chakra.div>
      )
    }

    // `brand` with no tint is the ACHROMATIC promotion, not a missing value: GitHub's mark
    // is ink, so ink at full strength is its brand colour.
    const color = tone === 'muted'
      ? 'fg.muted'
      : tone === 'default' || !def.tint
        ? 'fg.default'
        : { base: def.tint.light, _dark: def.tint.dark }

    // A vendor whose logo IS its colours (Slack) is drawn in them whenever the mark is.
    const full = tone === 'brand' ? def.color : undefined

    return (
      <chakra.div
        ref={ref}
        w={`${size}px`}
        h={`${size}px`}
        flexShrink={0}
        display="grid"
        placeItems="center"
        color={color}
      >
        <Svg
          viewBox={full ? full.viewBox : '0 0 24 24'}
          width={`${glyph}px`}
          height={`${glyph}px`}
          display="block"
          fill="currentColor"
          role={decorative ? undefined : 'img'}
          aria-hidden={decorative || undefined}
          aria-label={label}
        >
          {!decorative && <title>{label}</title>}
          {full ? full.paths.map(p => <path key={p.d} d={p.d} fill={p.fill} />) : <path d={def.path} />}
        </Svg>
      </chakra.div>
    )
  },
)

export { VENDOR_MARKS }
export type { VendorMarkDef, VendorTint } from './vendorMarks/types'
