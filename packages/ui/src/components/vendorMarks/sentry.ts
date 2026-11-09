// Sentry.
//
// inline <svg viewBox="0 0 50 44"> on Sentry's own branding page - the glyph shown by its 'Copy
// SVG / Download SVG' widget Sentry chevron/arch glyph. The page's path element holds the glyph
// and the SENTRY wordmark as separate subpaths inside one d; only the glyph subpath (the one
// beginning 'M29,2.26', which is exactly what the 0 0 50 44 viewBox frames) was taken - a
// subpath selection, not a redraw. Uniformly scaled+translated into 0 0 24 24 (scale 0.48050);
// SVG elliptical arcs were converted to quadratics by Skia at 0.02-unit tolerance. Blurple
// #7553FF and Black #181225 come from Sentry's own brand guide at
// https://live.standards.site/sentry (linked from sentry.io/branding as 'the brand guide'),
// whose palette is named Blurple #7553FF, Black #181225, Violet #36166B, Orchid #A737B4,
// Yorange #FDB81B, Hot Pink #FF45A8, Green #92DD00. Blurple clears the floor on all four
// canvases on its own; tint.dark is a modestly lightened Blurple for extra headroom on near-
// black.
//
// A COPY of assets/brand/vendor/sentry.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const sentry: VendorMarkDef = {
  id: 'sentry',
  path: 'M13.909 2.505L23.702 19.27C23.897 19.602 24 19.98 24 20.365C24.003 20.955 23.769 21.52 23.352 21.936C22.935 22.352 22.369 22.584 21.78 22.581L19.483 22.581Q19.527 21.668 19.483 20.75L21.77 20.75C21.901 20.753 22.024 20.685 22.091 20.573C22.159 20.461 22.161 20.321 22.097 20.207C21.919 20.015 12.425 3.447 12.17 3.308C11.995 3.205 11.77 3.263 11.666 3.437L9.422 7.281C14.583 10.607 17.587 16.427 17.307 22.561L11.392 22.561C11.669 18.513 9.787 14.619 6.442 12.322L5.333 14.244C7.982 16.152 9.44 19.307 9.177 22.561L2.195 22.561C1.814 22.559 1.441 22.46 1.109 22.273C0.601 21.986 0.228 21.507 0.076 20.944C-0.077 20.38 0.003 19.779 0.297 19.275L1.695 16.872C2.284 17.077 2.831 17.386 3.31 17.785L1.897 20.188C1.84 20.297 1.842 20.427 1.902 20.535C1.962 20.642 2.072 20.712 2.195 20.721L7.293 20.721C6.907 18.144 5.236 15.94 2.858 14.873L5.784 9.814C10.02 11.88 12.845 16.033 13.213 20.731L15.433 20.731C15.065 15.25 11.819 10.374 6.904 7.92L10.065 2.505C10.471 1.831 11.201 1.419 11.987 1.419C12.774 1.419 13.503 1.831 13.909 2.505Z',
  tint: { light: '#7553FF', dark: '#896DFF' },
  source: 'https://sentry.io/branding/',
  retrieved: '2026-09-08',
}
