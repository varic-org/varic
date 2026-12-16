// MongoDB.
//
// MongoDB's leaf, from MongoDB's own design system (LeafyGreen, @leafygreen-ui/logo
// MongoDBLogoMark): one filled path on 0 0 15 32.
// Scaled uniformly and centred into 0 0 24 24 by svgpathtools; no coordinate was authored by hand.
//
// A COPY of assets/brand/vendor/mongodb.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const mongodb: VendorMarkDef = {
  id: 'mongodb',
  path: 'M 14.093,2.676 C 13.085,1.48 12.207,0.266 12.029,0.014 C 12.01,-0.005 11.982,-0.005 11.964,0.014 C 11.786,0.266 10.918,1.48 9.909,2.676 C 1.25,13.707 11.273,21.142 11.273,21.142 L 11.357,21.198 C 11.431,22.347 11.618,24 11.618,24 L 11.992,24 L 12.365,24 C 12.365,24 12.552,22.356 12.627,21.198 L 12.711,21.133 C 12.72,21.142 22.752,13.707 14.093,2.676 M 12.001,20.983 C 12.001,20.983 11.553,20.6 11.431,20.404 L 11.431,20.385 L 11.973,8.374 C 11.973,8.336 12.029,8.336 12.029,8.374 L 12.571,20.385 L 12.571,20.404 C 12.449,20.6 12.001,20.983 12.001,20.983',
  tint: { light: '#00684A', dark: '#00ED64' },
  source: 'https://github.com/mongodb/leafygreen-ui/blob/main/packages/logo/src/Logos/MongoDBLogoMark.tsx',
  retrieved: '2026-12-16',
}
