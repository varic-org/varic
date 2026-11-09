import api from './axios'

export * from './integrationsCatalogTypes'
import type { IntegrationsCatalog } from './integrationsCatalogTypes'
import type { ChatScope } from './devtoolsService/chatTypes'

// ONE fetch per project for the page's lifetime. The catalog is a fact about the plane's
// package, not about the project — it changes when the app updates, never while a page is
// open — so every picker and card list on the tab shares one promise rather than each
// dialling the route. Keyed by project because a cloud project's answer comes from the cloud
// while a local one reads the bundle on this machine.
const cache = new Map<string, Promise<IntegrationsCatalog>>()

export function fetchIntegrationsCatalog(scope: ChatScope): Promise<IntegrationsCatalog> {
  const key = typeof scope === 'number' ? `p${scope}` : `w${scope.workspaceId}`
  let hit = cache.get(key)
  if (!hit) {
    hit = api
      .get(typeof scope === 'number'
        ? `/api/devtools/projects/${scope}/integrations/catalog/`
        : `/api/devtools/workspaces/${scope.workspaceId}/integrations/catalog/`)
      .then(r => r.data as IntegrationsCatalog)
    // A failure is not a fact worth remembering: the next render asks again.
    hit.catch(() => cache.delete(key))
    cache.set(key, hit)
  }
  return hit
}
