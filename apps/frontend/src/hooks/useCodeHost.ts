// The workspace's connection to one code host, as `GET /code-hosts/` serves it.
import { useCallback, useEffect, useRef, useState } from 'react'
import { codeHostService } from '../services/codeHostService'
import type { CodeHost, CodeHostId } from '../services/codeHostTypes'
import { extractError } from '../utils/apiError'

export interface CodeHostState {
  host: CodeHost | null
  loading: boolean
  error: string
  reload: () => Promise<void>
  /** Takes an answer an action already returned, without asking again. */
  set: (h: CodeHost) => void
}

/** `enabled` false asks nothing until it turns true (a mounted, closed dialog). */
export function useCodeHost(id: CodeHostId, workspaceId?: number, enabled = true, repos = true): CodeHostState {
  const [host, setHost] = useState<CodeHost | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const gen = useRef(0)

  const reload = useCallback(() => {
    const mine = ++gen.current
    return codeHostService.list(workspaceId, repos)
      .then(all => {
        if (gen.current !== mine) return
        setHost(all.find(h => h.host === id) ?? null)
        setError('')
      })
      .catch(e => { if (gen.current === mine) setError(extractError(e, 'Couldn’t read the GitHub connection. Try again.')) })
      .finally(() => { if (gen.current === mine) setLoading(false) })
  }, [id, workspaceId, repos])

  useEffect(() => { if (enabled) void reload() }, [enabled, reload])

  const set = useCallback((h: CodeHost) => { gen.current += 1; setHost(h); setError('') }, [])
  return { host, loading, error, reload, set }
}
