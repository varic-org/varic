// The team's accounts ("Everyone in <workspace>") on the desktop app's own page: read and changed
// on the Varic server through the shell (`teamService`), in the same `ProviderTarget` shape a
// project's or this computer's are, so one card draws all of them. Offline it holds the team's
// last answer (`at`) and changes nothing. A team holds keys and a server, never a sign-in.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { teamService } from '../../services/teamService'
import { statusOf } from '../../services/endpointService'
import type { CredentialCheck, WorkspaceKeys } from '../../services/devtoolsService'
import type { EndpointStatus } from '../../services/endpointTypes'
import type { ConnKind } from '../../types/providers'
import { REGISTRY, keyRejection } from '../../providers/registry'
import type { ProviderId } from '../../providers/types'
import { extractError } from '../../utils/apiError'
import { useCloudEpoch } from '../../hooks/useCloudEpoch'
import { isHeld, workspaceHeld } from './target'
import type { ProviderTarget } from './target'

export interface TeamTarget extends ProviderTarget {
  /** The hosted workspace's name. */
  workspace: string
  /** Why the server could not be read just now ('' when it was). */
  offline: string
  /** Offline: when the rows drawn were the server's ('' when they are live or there are none). */
  at: string
  /** The rows the team holds are known: read now, or kept from the last read. */
  known: boolean
  /** The hosted workspace these rows are of: what this card's changes name (null: not read). */
  hosted: number | null
}

const UNREAD = 'Your Varic server did not answer.'
// Offline or the server down, asked again this often, so the page recovers in place.
const RETRY_MS = 30_000

interface Snapshot {
  keys: WorkspaceKeys | null; server: EndpointStatus | null; offline: string; at: string; readAt: string; hosted: number | null
}
// The last team read per workspace, for this session: a page opened again draws it at once
// instead of a frame of "Not set up" before the read lands.
const last = new Map<number, Snapshot>()

/** `workspaceId`: this computer's copy of the active hosted workspace, or null (not the app's own
 *  page): then nothing is read and the answer is null. */
export function useTeamTarget(workspaceId: number | null): TeamTarget | null {
  const enabled = workspaceId !== null
  const kept = workspaceId !== null ? last.get(workspaceId) : undefined
  const [snap, setSnap] = useState<Snapshot | null>(kept ?? null)
  const { keys = null, server = null, offline = '', at = '', hosted = null } = snap ?? {}
  const ready = !!snap
  // What Check answered since the last read, per provider.
  const [checks, setChecks] = useState<Record<string, CredentialCheck>>({})

  const reload = useCallback(async (): Promise<string[]> => {
    if (!enabled) return []
    const [k, s] = await Promise.all([teamService.keys(), teamService.server()])
      .catch(() => [{ data: null, error: UNREAD, at: '', workspace: null }, { data: null, error: UNREAD, at: '', workspace: null }] as const)
    // Not answered and no reason: signed out, and the shell's sign-in is up. Keep what is drawn.
    if (!k.data && !k.error) return []
    // The keys decide "offline": a server read that failed alone keeps the server last drawn and
    // locks nothing -- the team's keys were just read.
    const offline = k.error
    const before = last.get(workspaceId!)
    const server = s.data ? statusOf(s.data) : s.error ? before?.server ?? null : null
    // A failed read with nothing kept by the shell: the rows drawn stay, marked from when they
    // were read -- never shown as live a moment longer, never dropped to blank.
    const held = offline && !k.data && before?.keys
    const next: Snapshot = held
      ? { ...before, offline, at: before.at || before.readAt }
      : { keys: k.data, server, offline, at: k.at || s.at,
        readAt: offline ? before?.readAt ?? '' : new Date().toISOString(), hosted: k.workspace ?? s.workspace ?? before?.hosted ?? null }
    last.set(workspaceId!, next)
    setSnap(next)
    setChecks({})
    return REGISTRY.map(p => p.id).filter(id => isHeld(workspaceHeld(next.keys, next.server, id)))
  }, [enabled, workspaceId])

  const epoch = useCloudEpoch()
  useEffect(() => {
    if (!enabled) return
    void reload()
    const again = () => void reload()
    // The network gone: the rows drawn are last-seen at once, not after a read times out.
    const gone = () => setSnap(prev => (prev && !prev.offline
      ? { ...prev, offline: 'You’re offline.', at: prev.at || prev.readAt } : prev))
    window.addEventListener?.('online', again)
    window.addEventListener?.('offline', gone)
    const off = window.varic?.onCloudChanged?.(again)
    return () => { window.removeEventListener?.('online', again); window.removeEventListener?.('offline', gone); off?.() }
  }, [enabled, reload, epoch])
  // While the server cannot be read, ask again until it can: back by itself, no revisit.
  useEffect(() => {
    if (!enabled || !offline) return
    const timer = window.setInterval(() => void reload(), RETRY_MS)
    return () => window.clearInterval(timer)
  }, [enabled, offline, reload])

  return useMemo(() => {
    if (!enabled) return null
    const then = (p: Promise<unknown>) => p.then(() => reload()).then(() => undefined)
    // Offline the shell keeps no address: the team's server is shown by name.
    const held = (id: ProviderId) => {
      const h = workspaceHeld(keys, server, id, null, checks[id])
      return { ...h, plan: false, account: '', server: h.server && !server?.host ? 'Team server' : h.server }
    }
    return {
      scope: { workspaceId: workspaceId! },
      ready, error: '',
      canEdit: !!keys?.can_edit && !offline,
      held,
      reload,
      transport: method => (method === 'api_key' ? {
        reject: (k: ConnKind, v: string) => keyRejection(k, v),
        save: (k: ConnKind, v: string) => teamService.saveKey(hosted, k, v).then(() => ({ ok: true }),
          e => ({ ok: false, error: extractError(e, 'That didn’t save. Try again.') })),
      } : { reject: () => 'A sign-in works only on this computer, so the team uses an API key.' }),
      removeKey: id => then(teamService.removeKey(hosted, id)),
      check: keys?.can_edit && !offline ? id => teamService.checkKey(hosted, id).then(c => setChecks(prev => ({ ...prev, [id]: c }))) : undefined,
      signOut: () => Promise.reject(new Error('A team holds no sign-in.')),
      serverStatus: server,
      workspace: keys?.workspace ?? '',
      offline, at,
      known: !!keys,
      hosted,
    }
  }, [enabled, workspaceId, ready, keys, server, offline, at, hosted, checks, reload])
}
