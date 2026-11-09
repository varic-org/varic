// Slack.
//
// Slack's own marketing asset CDN - the mark served as the site logo on
// https://slack.com/media-kit and slack.com generally Slack octothorpe mark. FLATTENED: Slack's
// file is 8 separate fill paths in 4 brand colours (#E3066A, #00B3FF, #41B658, #FCC003), each a
// rounded bar or knob; they are disjoint, so a boolean UNION (skia-pathops) is an exact,
// lossless merge into one silhouette - no shape was redrawn and nothing overlaps or cancels.
// Then uniform scale+translate into 0 0 24 24 (scale 0.44562). Rendered and eyeball-verified
// against the original. SOURCING CAVEAT: Slack's brand centre pages (brand.slackhq.com/logo)
// now 404 and the Slack asset library (salesforce.widencollective.com/c/yn6bxnam, linked from
// slack.com/media-kit) is sign-in gated, so the vendor-hosted site asset was used instead -
// still Slack's own file on Slack's own CDN, no aggregator. Aubergine #4A154B verified from the
// Slack Brand Centre's own stylesheet (https://cdn.prod.website-
// files.com/621c8d7ad9e04933c4e51ffb/css/slack-4e34f1.aed307a7f.css,
// ':root{—aubergine:#4a154b}').
//
// A COPY of assets/brand/vendor/slack.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const slack: VendorMarkDef = {
  id: 'slack',
  path: 'M8.843 6.322C10.241 6.322 11.361 7.451 11.361 8.84C11.361 10.229 10.232 11.359 8.843 11.359L2.518 11.359C1.121 11.359 0 10.229 0 8.84C0 7.451 1.129 6.322 2.518 6.322ZM15.157 17.693C13.76 17.693 12.639 16.564 12.639 15.174C12.639 13.785 13.768 12.656 15.157 12.656L21.482 12.656C22.879 12.656 24 13.785 24 15.174C24 16.564 22.871 17.693 21.482 17.693ZM17.686 8.844C17.686 10.242 16.557 11.362 15.167 11.362C13.778 11.362 12.649 10.233 12.649 8.844L12.649 2.528C12.649 1.13 13.778 0.01 15.167 0.01C16.557 0.01 17.686 1.13 17.686 2.528ZM6.315 15.175C6.315 13.777 7.444 12.656 8.834 12.656C10.223 12.656 11.352 13.785 11.352 15.175L11.352 21.474C11.352 22.871 10.223 23.992 8.834 23.992C7.444 23.992 6.315 22.871 6.315 21.474ZM5.06 15.174C5.06 16.572 3.931 17.693 2.542 17.693C1.152 17.693 0.015 16.564 0.015 15.174C0.015 13.785 1.144 12.656 2.533 12.656L5.051 12.656L5.051 15.174L5.06 15.174ZM15.157 18.954C16.555 18.954 17.675 20.084 17.675 21.473C17.675 22.862 16.546 23.991 15.157 23.991C13.768 23.991 12.639 22.862 12.639 21.473L12.639 18.954ZM18.942 8.84C18.942 7.443 20.072 6.322 21.461 6.322C22.85 6.322 23.979 7.451 23.979 8.84C23.979 10.23 22.85 11.359 21.461 11.359L18.942 11.359ZM8.842 5.045C7.444 5.045 6.324 3.916 6.324 2.526C6.324 1.137 7.453 0.008 8.842 0.008C10.231 0.008 11.36 1.137 11.36 2.526L11.36 5.045Z',
  tint: { light: '#4A154B', dark: '#B374B4' },
  source: 'https://a.slack-edge.com/9cc0056/marketing/img/nav/logo.svg',
  retrieved: '2026-09-08',
}
