/**
 * The plugin hook, frontend half — the DEFINITION. A plugin lives in its own checkout and
 * reaches this app through the `@plugin` import alone (`plugin.alias.mjs` resolves it to that
 * checkout when VARIC_PLUGIN_PATH is set, and to `./stub.ts` otherwise).
 *
 * Nothing else in this tree imports from a plugin checkout. Core code that needs to know
 * whether one is present reads `loaded` off the `@plugin` module; it never checks for a
 * feature by name.
 */
import type { ReactElement } from 'react'

export interface PluginRoute {
  /** Mounted inside the signed-in, workspace-scoped shell, so `/settings/...` shapes fit. */
  path: string
  element: ReactElement
}

export interface PluginModule {
  loaded: boolean
  /** Extra routes the shell renders after its own. Empty without a plugin. */
  routes: readonly PluginRoute[]
}
