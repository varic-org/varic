// CubeAPM.
//
// The cube mark from cubeapm.com's own header logo (cubeapm-logo.svg, viewBox 0 0 185 45): its
// first two paths, the outline and the centre square, joined and scaled by 24/45 into 0 0 24 24
// — M/H/V/Z only, so every coordinate maps exactly. The CUBEAPM wordmark beside it was not
// taken. #0F62E6 is the logo's own fill; tint.dark is a lighter shade for headroom on near-black.
//
// A COPY of assets/brand/vendor/cubeapm.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const cubeapm: VendorMarkDef = {
  id: 'cubeapm',
  path: 'M23.25 23.25H0.75V0.75H23.25V14.25H18.75V5.25H5.25V18.75H23.25ZM9.75 9.75H14.25V14.25H9.75Z',
  tint: { light: '#0F62E6', dark: '#3D82F0' },
  source: 'https://cubeapm.com/wp-content/uploads/2025/07/cubeapm-logo.svg',
  retrieved: '2026-12-16',
}
