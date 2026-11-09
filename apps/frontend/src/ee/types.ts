/**
 * The premium seam, frontend half — the DEFINITION. The provider lives in a private
 * repository and reaches this app through the `@ee` import alone (`ee.alias.mjs` resolves it
 * to that checkout when VARIC_EE_PATH is set, and to `./stub.ts` otherwise).
 *
 * Nothing else in this tree imports from the private checkout. Core code that needs to know
 * the edition reads `edition` off the `@ee` module; it never checks for a feature by name.
 */
import type { ReactElement } from 'react'

export type Edition = 'community' | 'enterprise'

export interface EeRoute {
  /** Mounted inside the signed-in, workspace-scoped shell, so `/settings/...` shapes fit. */
  path: string
  element: ReactElement
}

export interface EeModule {
  edition: Edition
  /** Extra routes the shell renders after its own. Empty in the community edition. */
  routes: readonly EeRoute[]
}
