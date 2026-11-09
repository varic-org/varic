import api from './axios'
import type { ProviderScope, ProvidersView } from '../providers/types'

const params = (scope: ProviderScope) => ('projectId' in scope ? { project_id: scope.projectId }
  : 'workspaceId' in scope ? { workspace_id: scope.workspaceId } : { local: scope.local })

export const providersService = {
  /** The registry as this scope sees it: each provider, how it may connect here, and whether it
   *  is connected (`services/backend/devtools/api/providers.py`). */
  list: (scope: ProviderScope): Promise<ProvidersView> =>
    api.get('/api/devtools/providers/', { params: params(scope) }).then(r => r.data),
}
