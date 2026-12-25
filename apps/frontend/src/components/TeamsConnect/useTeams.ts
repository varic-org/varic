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
  // By value: a caller's scope object is often new each render, which must not ask again.
  const key = scope && JSON.stringify(scope)
  const load = useCallback(async () => {
    if (!key) return
    try { setStatus(await service.teams(JSON.parse(key))); setError('') }
    catch (e) { setError(extractError(e, 'Could not check Teams.')) }
  }, [key])
  useEffect(() => { void load() }, [load])
  // Where Teams can't be (a personal workspace) nothing changes: no polling.
  const can = status?.available !== false
  useEffect(() => {
    if (!can) return
    const timer = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [load, can])
  return { status, setStatus, error, load }
}

/** Saves the Teams app package as varic-teams.zip. */
export async function downloadTeamsApp(scope: ChatScope): Promise<void> {
  let blob: Blob
  try { blob = await service.teamsManifest(scope) } catch (e) { throw await withServerMessage(e) }
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = 'varic-teams.zip'
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** A refused blob download carries the server's JSON as a Blob: read it, so the message shows. */
async function withServerMessage(e: unknown): Promise<unknown> {
  const res = (e as { response?: { data?: unknown } } | null)?.response
  if (res?.data instanceof Blob) {
    try { res.data = JSON.parse(await res.data.text()) } catch { /* not JSON: keep the generic message */ }
  }
  return e
}
