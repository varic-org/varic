// Microsoft Teams.
//
// Microsoft's own Fluent UI brand-icon CDN, the Teams product icon, flattened into one
// silhouette: see the provenance comment in assets/brand/vendor/teams.svg.
//
// A COPY of assets/brand/vendor/teams.svg, held to it character for character by
// apps/frontend/test/vendor_marks.test.mjs.
import type { VendorMarkDef } from './types'

export const teams: VendorMarkDef = {
  id: 'teams',
  path: 'M9.5 5.25C9.5 3.455 10.955 2 12.75 2C14.545 2 16 3.455 16 5.25C16 7.045 14.545 8.5 12.75 8.5C12.492 8.5 12.241 8.47 12 8.413V9.5H21.55C22.075 9.5 22.5 9.925 22.5 10.45V15.509C22.5 17.437 20.937 19 19.008 19H18.992C18.462 19 17.959 18.882 17.509 18.671C16.647 20.589 14.742 21.945 12.5 22C9.824 21.935 7.629 20.015 7.113 17.5H1.916C1.41 17.5 1 17.09 1 16.583V7.417C1 6.91 1.41 6.5 1.916 6.5H9.749C9.589 6.115 9.5 5.693 9.5 5.25ZM17.5 6.25C17.5 5.007 18.507 4 19.75 4C20.993 4 22 5.007 22 6.25C22 7.493 20.993 8.5 19.75 8.5C18.507 8.5 17.5 7.493 17.5 6.25ZM8.912 9.989V9.021H4.088V9.989H5.912V14.979H7.08V9.989Z',
  tint: { light: '#5059C9', dark: '#7B83EB' },
  // Teams' logo in its own colours, drawn whenever the mark is in colour: a COPY of
  // assets/brand/vendor/teams.color.svg.
  color: {
    viewBox: '0 0 48 48',
    paths: [
      { fill: '#5059C9', d: 'M31.993 19H43.1C44.149 19 45 19.851 45 20.9V31.017C45 34.874 41.874 38 38.017 38H37.984C34.127 38.001 31 34.874 31 31.017V19.993C31 19.445 31.445 19 31.993 19Z' },
      { fill: '#5059C9', d: 'M35 12.5C35 14.985 37.015 17 39.5 17C41.985 17 44 14.985 44 12.5C44 10.015 41.985 8 39.5 8C37.015 8 35 10.015 35 12.5Z' },
      { fill: '#7B83EB', d: 'M19 10.5C19 14.09 21.91 17 25.5 17C29.09 17 32 14.09 32 10.5C32 6.91 29.09 4 25.5 4C21.91 4 19 6.91 19 10.5Z' },
      { fill: '#7B83EB', d: 'M34.167 19H15.833C14.796 19.026 13.976 19.886 14 20.923V32.462C13.855 38.684 18.778 43.848 25 44C31.222 43.848 36.145 38.684 36 32.462V20.923C36.024 19.886 35.204 19.026 34.167 19Z' },
      { fill: '#4B53BC', d: 'M3.833 13H22.167C23.179 13 24 13.821 24 14.833V33.167C24 34.179 23.179 35 22.167 35H3.833C2.821 35 2 34.179 2 33.167V14.833C2 13.821 2.821 13 3.833 13Z' },
      { fill: '#FFFFFF', d: 'M17.824 19.978H14.159V29.958H11.824V19.978H8.176V18.042H17.824V19.978Z' },
    ],
  },
  source: 'https://res.cdn.office.net/files/fabric-cdn-prod_20230815.002/assets/brand-icons/product/svg/teams_48x1.svg',
  retrieved: '2026-12-25',
}
