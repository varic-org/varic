/**
 * No plugin: what `@plugin` resolves to when no plugin checkout is configured.
 * An absent capability, not a placeholder — no routes, nothing to render, nothing to gate.
 */
import type { PluginModule } from './types'

const plugin: PluginModule = {
  loaded: false,
  routes: [],
}

export default plugin
