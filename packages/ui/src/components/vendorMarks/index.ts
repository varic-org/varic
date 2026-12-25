// The installed vendor marks. EXPLICIT, never a glob: the barrel is the reviewed surface,
// the same rule `components/index.ts` follows, and an unlisted file is a mark that nothing
// can reach rather than one that silently ships.
//
// Adding a vendor:
//   1. Save the vendor's OWN artwork to `assets/brand/vendor/<id>.svg` — the vendor's brand
//      or press page, never a logo aggregator — with the source URL and retrieval date in
//      an XML comment. One path, `viewBox="0 0 24 24"`, no fills, no `<image>`.
//   2. Add `<id>.ts` beside this file with the path as a constant.
//   3. Add the two lines below.
//   4. `npm test -w apps/frontend` — `vendor_marks.test.mjs` checks the rest.
//
// A vendor with NO mark is not a problem to solve here: `VendorMark` draws a bordered
// letter, which is visibly a placeholder. A generic plug glyph would be claiming to be a
// logo, so there is deliberately no default artwork to fall back to.
import type { VendorMarkDef } from './types'
import { github } from './github'
import { anthropic } from './anthropic'
import { slack } from './slack'
import { teams } from './teams'
import { postgres } from './postgres'
import { sentry } from './sentry'
import { atlassian } from './atlassian'
import { linear } from './linear'
import { mysql } from './mysql'
import { mongodb } from './mongodb'
import { cubeapm } from './cubeapm'

export type { VendorMarkDef, VendorTint } from './types'

export const VENDOR_MARKS: Record<string, VendorMarkDef> = {
  github,
  anthropic,
  slack,
  teams,
  postgres,
  sentry,
  atlassian,
  linear,
  mysql,
  mongodb,
  cubeapm,
}
