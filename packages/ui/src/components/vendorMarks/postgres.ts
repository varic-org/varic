// Postgres.
//
// linked from https://wiki.postgresql.org/wiki/Logo Slonik the elephant, as a SOLID SILHOUETTE.
// FLATTENED: PostgreSQL publishes no fill-based monochrome mark - the two 1-colour SVGs
// (1color_blue/black/white) are STROKE line-art (fill:none, stroke-width 12.465), which at 24px
// would render sub-pixel-thin. The silhouette here is PostgreSQL's own outer contour path
// (path[0] of the 3-colour logo, style 'fill:#000000;stroke:#000000;stroke-
// width:37.3953;linecap:butt;linejoin:miter') converted exactly: its stroke was outlined to a
// fill with Skia at that literal width/cap/join and unioned with its own fill, then uniformly
// scaled+translated into 0 0 24 24 (scale 0.053878). No coordinate was authored by hand.
// Rendered side by side with the real 3-colour logo: the silhouette traces the genuine outer
// contour precisely; only the interior white detail lines and eyes are absent, which is
// inherent to a solid silhouette. Blue #336791 is the body fill in PostgreSQL's own 3-colour
// SVG. (An alternative faithful-to-source line-art path exists, built from the official
// 1color_blue SVG by outlining every stroke - 5736 chars and too thin at 24px - available on
// request.) At 24px the silhouette reads as a compact elephant-head blob; it is recognisable
// but is the least legible of the six at that size.
//
// A COPY of assets/brand/vendor/postgres.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const postgres: VendorMarkDef = {
  id: 'postgres',
  path: 'M7.014 17.336Q6.4 17.848 5.694 17.878Q4.777 17.917 3.974 17.137Q2.961 16.152 2.061 13.703Q1.389 11.877 0.869 9.554Q0.424 7.57 0.38 6.677Q0.219 3.467 1.779 1.818Q3.066 0.457 5.325 0.335Q6.808 0.254 8.578 0.712Q9.111 0.851 9.545 0.997Q10.839 0.229 12.557 0.257Q13.469 0.272 14.276 0.413Q14.567 0.323 15.016 0.227Q16.139 -0.013 17.247 0.001Q18.816 0.019 20.134 0.553Q21.805 1.229 22.94 2.679Q23.543 3.45 23.519 4.987Q23.499 6.268 23.07 7.932Q22.634 9.619 21.867 11.346Q21.297 12.632 20.606 13.794Q21.086 13.777 21.814 13.627Q22.687 13.447 23.183 13.824Q23.69 14.209 23.629 14.849Q23.597 15.178 23.389 15.492Q22.907 16.219 21.711 16.774Q21.172 17.025 20.393 17.153Q19.66 17.274 19 17.244L18.979 17.243L18.794 17.227Q18.787 17.286 18.779 17.351Q18.766 17.465 18.757 17.541Q18.668 20.94 17.663 22.37Q17.158 23.089 16.368 23.474Q15.862 23.72 15.016 23.901Q12.397 24.463 11.539 21.833Q11.502 21.718 11.488 21.682Q11.192 20.883 11.111 18.852Q11.103 18.67 11.093 18.283Q11.087 18.067 11.08 17.884Q10.667 18.063 10.199 18.143Q9.28 18.3 8.253 18.043Q7.41 17.832 7.014 17.336Z',
  tint: { light: '#336791', dark: '#4082B7' },
  source: 'https://wiki.postgresql.org/images/a/a4/PostgreSQL_logo.3colors.svg',
  retrieved: '2026-09-08',
}
