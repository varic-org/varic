import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { readCredentialCaveat } from '../../utils/routeCaveat'
import type { CreateCaveat } from '../../utils/routeCaveat'

/**
 * Take the caveat off the arriving location ONCE, then wipe the history entry.
 *
 * CLEARED ON READ because the fact belongs to the create that produced it. Left in
 * place it would come back on a refresh, on a back-nav, and on every remount of this
 * page — a message outliving its own cause, which is precisely the defect the error
 * channel on ProjectsPage had (nothing ever reset it) one layer up.
 *
 * NOT A TIMER. "The credential will not survive a restart" is durable and actionable;
 * a notice that evaporates after eight seconds loses it. It stays until dismissed.
 *
 * The effect runs before the ?conv consumer in index.tsx on purpose — both replace the
 * entry on mount, and the later one wins, so a replace built from a stale `search`
 * would put back the param the other one just stripped.
 */
export function useRouteCaveat() {
  const { pathname, search, hash, state } = useLocation()
  const navigate = useNavigate()
  const [caveat, setCaveat] = useState<CreateCaveat | null>(null)

  useEffect(() => {
    const arriving = readCredentialCaveat(state)
    if (!arriving) return
    setCaveat(arriving)
    navigate(pathname + search + hash, { replace: true, state: null })
  }, [state, pathname, search, hash, navigate])

  const dismissCaveat = useCallback(() => setCaveat(null), [])
  return { caveat, dismissCaveat }
}
