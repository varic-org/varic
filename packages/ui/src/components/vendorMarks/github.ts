// GitHub.
//
// official logo pack linked from https://github.com/logos ->
// https://brand.github.com/foundations/logo; file: 'GitHub
// Logos/SVG/GitHub_Invertocat_Black.svg' Invertocat mark. GitHub's file is already a SINGLE
// fill-based path (viewBox 0 0 98 96, fill=black); geometry is unmodified apart from a uniform
// scale+translate into viewBox 0 0 24 24 (scale 0.24490, bbox fitted and centred; source bbox
// 0,0-98,94.926). Achromatic by request: tint null, render in ink. IMPORTANT for the consumer:
// because tint is null this mark must be painted with the theme's ink (e.g. currentColor / a
// near-black in light mode, a near-white in dark mode) - painting it a fixed black makes it
// invisible on the dark canvases.
//
// A COPY of assets/brand/vendor/github.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const github: VendorMarkDef = {
  id: 'github',
  path: 'M10.148 17.369C9.867 17.603 9.563 17.955 9.164 18.353C8.625 18.892 8.25 19.103 7.664 19.103C7.078 19.103 6.586 18.798 6.117 18.119C5.508 17.251 4.922 16.83 4.242 16.83C3.773 16.83 3.305 17.04 3.305 17.322C3.305 17.462 3.398 17.58 3.68 17.603C4.219 17.673 4.5 18.048 4.758 18.681C5.414 20.251 6.328 21.095 7.875 21.095C8.25 21.095 8.672 21.001 9 20.861L9 22.736C9 23.369 8.391 23.79 7.758 23.556C3.305 21.939 0 17.626 0 12.423C0 5.79 5.344 0.376 11.977 0.376C18.609 0.376 24 5.79 24 12.423C24 17.673 20.672 21.915 16.43 23.533C15.727 23.814 15.141 23.415 15.141 22.712L15.141 20.275C15.141 18.986 14.602 17.861 13.805 17.345C16.945 16.947 19.125 14.767 19.125 11.884C19.125 10.665 18.727 9.47 17.977 8.58C18.281 7.783 18.234 6.142 17.906 5.509C16.969 5.392 15.68 5.884 14.953 6.54C14.109 6.283 13.172 6.142 12.023 6.142C10.875 6.142 9.937 6.283 9.047 6.564C8.297 5.884 7.031 5.392 6.094 5.509C5.742 6.189 5.695 7.83 6 8.603C5.297 9.447 4.875 10.712 4.875 11.884C4.875 14.767 7.055 16.994 10.148 17.369Z',
  // ACHROMATIC ON PURPOSE — this mark is ink, so it promotes to fg.default rather than
  // to a colour, which is still a promotion and is what the artwork actually is.
  source: 'https://brand.github.com/GitHub_Logos.zip',
  retrieved: '2026-09-08',
}
