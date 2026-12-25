import { useCallback, useEffect, useState } from 'react'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { ChatScope } from '../../services/agentsTriggerService'
import type { TeamsConnection } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'

const POLL_MS = 5000

/** The workspace's Teams connection, polled while mounted; `scope` null reads nothing. */
export function useTeamsStatus(scope: ChatScope | null) {
  const [status, setStatus] = useState<TeamsConnection | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    if (!scope) return
    try { setStatus(await service.teams(scope)); setError('') }
    catch (e) { setError(extractError(e, 'Could not check Teams.')) }
  }, [scope])
  useEffect(() => {
    void load()
    const timer = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [load])
  return { status, setStatus, error, load }
}

/** Saves the Teams app package as varic-teams.zip. */
export async function downloadTeamsApp(scope: ChatScope): Promise<void> {
  const url = URL.createObjectURL(await service.teamsManifest(scope))
  const a = document.createElement('a')
  a.href = url; a.download = 'varic-teams.zip'
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
