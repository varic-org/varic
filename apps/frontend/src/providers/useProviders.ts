// The providers one scope may connect, and how: asked of the server, which knows the plane and
// where a project runs. Every connect surface reads it, so the same scope offers the same list.
import { useCallback, useEffect, useState } from 'react'
import { providersService } from '../services/providersService'
import type { ProviderScope, ProvidersView } from './types'

export const scopeKey = (scope: ProviderScope) => ('projectId' in scope ? `p${scope.projectId}`
  : 'workspaceId' in scope ? `w${scope.workspaceId}` : `new-${scope.local ? 'local' : 'cloud'}`)

export function useProviders(scope: ProviderScope | null) {
  const key = scope ? scopeKey(scope) : ''
  const [view, setView] = useState<ProvidersView | null>(null)
  const [error, setError] = useState(false)
  const load = useCallback(() => {
    if (!scope) return Promise.resolve(null)
    return providersService.list(scope)
      .then(v => { setView(v); setError(false); return v })
      .catch(() => { setError(true); return null })
  }, [key])
  useEffect(() => { setView(null); void load() }, [load])
  return { view, error, reload: load }
}
