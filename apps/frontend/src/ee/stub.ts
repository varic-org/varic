/**
 * The community edition: what `@ee` resolves to when no private checkout is configured.
 * An absent capability, not a placeholder — no routes, nothing to render, nothing to gate.
 */
import type { EeModule } from './types'

const ee: EeModule = {
  edition: 'community',
  routes: [],
}

export default ee
