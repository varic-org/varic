import api from './axios'
import type { LiveModels, ProviderScope, ProvidersView, UsedModel } from '../providers/types'

const params = (scope: ProviderScope) => ('projectId' in scope ? { project_id: scope.projectId }
  : 'workspaceId' in scope ? { workspace_id: scope.workspaceId } : { local: scope.local })

export const providersService = {
  /** The registry as this scope sees it: each provider, how it may connect here, and whether it
   *  is connected (`services/backend/devtools/api/providers.py`). */
  list: (scope: ProviderScope): Promise<ProvidersView> =>
    api.get('/api/devtools/providers/', { params: params(scope) }).then(r => r.data),
  /** Everything a gateway serves now, once: the picker filters it as the person types. Always
   *  answers for a gateway -- `source: 'unavailable'` when it could not be read. */
  models: (provider: string): Promise<LiveModels> =>
    api.get(`/api/devtools/providers/${provider}/models/`).then(r => r.data),
  /** The gateway models this scope's workspace ran work on, newest first. */
  used: (provider: string, scope: { projectId: number } | { workspaceId: number }): Promise<UsedModel[]> =>
    api.get(`/api/devtools/providers/${provider}/used/`, { params: params(scope) }).then(r => r.data.models),
}
