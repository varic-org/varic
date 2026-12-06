// WHERE a connect lands: a project's own accounts, or a workspace's (its team on the Varic server,
// just me on this computer in the desktop app). One shape for both, so `HoldersRow` draws every
// provider the same way whichever it is; the create wizard hands its own (`ProjectModal/draft.ts`).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { devtoolsService } from '../../services/devtoolsService'
import type { CredentialCheck, CredentialStatus, WorkspaceKeys } from '../../services/devtoolsService'
import { agentsLocalService } from '../../services/agentsLocalService'
import { endpointService } from '../../services/endpointService'
import type { EndpointStatus } from '../../services/endpointTypes'
import type { ConnTransport } from '../../hooks/useProviderConnections'
import type { ConnKind } from '../../types/providers'
import { OAUTH_TOKEN_RE, REGISTRY, keyRejection } from '../../providers/registry'
import type { ActingKey, ProviderId, ProviderScope } from '../../providers/types'
import { providersService } from '../../services/providersService'
import { extractError } from '../../utils/apiError'
import { useCloudEpoch } from '../../hooks/useCloudEpoch'
import { projectConnected } from '../ModelPicker/catalog'

export interface Held {
  /** An API key is stored; `tail` is its ending when the server shows one. */
  key: boolean
  tail: string
  /** The personal plan is stored: a Claude subscription, a ChatGPT sign-in. */
  plan: boolean
  account: string
  check?: CredentialCheck
  /** The model server's address, '' when none. */
  server: string
  /** Shown here but held by the workspace (the create wizard's line): nothing to change or
   *  remove on this line, only to connect its own. */
  inherited?: boolean
}

export const NOTHING: Held = { key: false, tail: '', plan: false, account: '', server: '' }
export const isHeld = (h: Held) => h.key || h.plan || !!h.server

export type LaneMethod = 'api_key' | 'subscription'

export interface ProviderTarget {
  scope: ProviderScope
  /** Nothing is stored until a later Create (the wizard). */
  draft?: boolean
  ready: boolean
  error: string
  canEdit: boolean
  held: (id: ProviderId) => Held
  /** Re-read; resolves to the providers connected here. */
  reload: () => Promise<string[]>
  /** The machine a key or Claude-plan connect runs on (`ConnectDialog`); the wizard's holds it. */
  transport?: (method: LaneMethod) => ConnTransport
  removeKey: (id: ProviderId) => Promise<void>
  signOut: (id: ProviderId) => Promise<void>
  /** Ask the vendor whether the stored key works (a project's). */
  check?: (id: ProviderId) => Promise<void>
  /** The wizard's own server fields, for a project not yet created. */
  serverFields?: ReactNode
  /** Which Claude login a project's runs spend when it holds both (a project's). */
  modelAccess?: { value: 'subscription' | 'api_key'; set: (v: 'subscription' | 'api_key') => Promise<void> }
  /** The model server held here (My model): its models and their Test server results. */
  serverStatus?: EndpointStatus | null
}

const keyOf = (keys: WorkspaceKeys | null, p: string) => !!keys?.keys.some(k => k.provider === p)

function projectHeld(status: CredentialStatus | null, server: EndpointStatus | null, id: ProviderId): Held {
  if (!status) return NOTHING
  const tail = status.key_tails?.[id] ?? ''
  // The project's own key only: a workspace or team key acting for it is not the project's.
  const key = !!tail
  const account = id === 'openai' ? status.chatgpt_account ?? '' : ''
  return {
    key, tail: keyTail(tail), account: account === 'signed in' ? '' : account,
    plan: id === 'anthropic' ? !!status.subscription_set : !!account,
    check: status.provider_checks?.[id],
    server: id === 'endpoint' && server?.connected ? server.host || 'connected' : '',
  }
}

/** `acting`: the key work here would spend (`GET /providers/` `key`). One with a tail is the
 *  workspace's own stored key, so its ending and its vendor's last check are this line's. */
export function workspaceHeld(keys: WorkspaceKeys | null, server: EndpointStatus | null, id: ProviderId,
  acting?: ActingKey | null, checked?: CredentialCheck): Held {
  const account = id === 'openai' ? keys?.chatgpt_account ?? '' : ''
  const key = keyOf(keys, id)
  const own = key && acting?.tail ? acting : null
  return {
    key, tail: own ? keyTail(own.tail!) : '', account: account === 'signed in' ? '' : account,
    plan: id === 'anthropic' ? keyOf(keys, 'subscription') : !!account,
    check: checked ?? (own?.refused ? { ok: false, at: '', error: '' } : undefined),
    server: id === 'endpoint' && server?.connected ? server.host || 'connected' : '',
  }
}

/** A key's last four characters, as every line shows it (`··x7Qa`). */
export const keyTail = (tail: string) => tail.slice(-4)

/** The accounts a project or a workspace holds, read when `enabled`. `onStatus`: a project's
 *  fresh credential status after every read; `onProviders`: the connected providers. */
export function useSavedTarget(
  scope: { projectId: number } | { workspaceId: number } | null,
  { enabled = true, onStatus, onProviders }: {
    enabled?: boolean
    onStatus?: (s: CredentialStatus) => void
    onProviders?: (p: string[]) => void
  } = {},
): ProviderTarget | null {
  const projectId = scope && 'projectId' in scope ? scope.projectId : null
  const workspaceId = scope && 'workspaceId' in scope ? scope.workspaceId : null
  const [status, setStatus] = useState<CredentialStatus | null>(null)
  const [keys, setKeys] = useState<WorkspaceKeys | null>(null)
  const [server, setServer] = useState<EndpointStatus | null>(null)
  // A workspace's: whose key acts per provider, and what Check answered since the last read.
  const [acting, setActing] = useState<Record<string, ActingKey | null | undefined>>({})
  const [checks, setChecks] = useState<Record<string, CredentialCheck>>({})
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const cb = useRef({ onStatus, onProviders })
  cb.current = { onStatus, onProviders }
  const where = projectId ?? (workspaceId !== null ? { workspaceId } : null)

  const reload = useCallback(async (): Promise<string[]> => {
    if (where === null) return []
    const endpoint = endpointService.get(where).catch(() => null)
    try {
      let held: (id: ProviderId) => Held
      let also: string[] = []
      const srv = await endpoint
      if (projectId !== null) {
        const s = await devtoolsService.getCredentialStatus(projectId)
        setStatus(s)
        cb.current.onStatus?.(s)
        held = id => projectHeld(s, srv, id)
        also = projectConnected([], s)
      } else {
        // The acting keys are an addition to the names: a read of them that fails costs the
        // tails, never the card.
        const [k, view] = await Promise.all([devtoolsService.getWorkspaceKeys(workspaceId!),
          providersService.list({ workspaceId: workspaceId! }).catch(() => null)])
        setKeys(k)
        setActing(Object.fromEntries((view?.providers ?? []).map(p => [p.id, p.key])))
        setChecks({})
        held = id => workspaceHeld(k, srv, id)
      }
      setServer(srv)
      setError('')
      const on = REGISTRY.map(p => p.id).filter(id => isHeld(held(id)) || also.includes(id))
      cb.current.onProviders?.(on)
      return on
    } catch (e) {
      setError(extractError(e, 'Couldn’t read the AI accounts here.'))
      return []
    } finally { setReady(true) }
  }, [projectId, workspaceId])

  // Read again when the hosted workspace changes: same local id, another workspace's rows (R622).
  const epoch = useCloudEpoch()
  useEffect(() => { if (enabled) void reload() }, [enabled, reload, epoch])

  return useMemo(() => {
    if (projectId === null && workspaceId === null) return null
    const project = projectId !== null
    const putKey = (id: ProviderId, value: string) => devtoolsService.putCredentials(projectId!,
      id === 'anthropic' ? { anthropic_key: value } : { provider_keys: { [id]: value } })
    const ok = (p: Promise<unknown>) => p.then(() => ({ ok: true })).catch(e => ({ ok: false, error: extractError(e, 'That didn’t save. Try again.') }))
    // A sign-in is this computer's only: the shell captures it in MAIN and stores it, for a project
    // or for the workspace (just me). Hosted has no shell, so no sign-in.
    const shell = typeof window !== 'undefined' ? window.varic : undefined
    const signIn = project
      ? shell?.generateSubscriptionToken && { start: () => shell.generateSubscriptionToken(projectId!), cancel: () => shell.cancelSubscriptionToken(projectId!) }
      : shell?.generateWorkspaceSubscriptionToken && { start: () => shell.generateWorkspaceSubscriptionToken!(workspaceId!), cancel: () => shell.cancelWorkspaceSubscriptionToken!(workspaceId!) }
    const transport = (method: LaneMethod): ConnTransport => method === 'api_key' ? {
      reject: (k: ConnKind, v: string) => keyRejection(k, v),
      save: (k: ConnKind, v: string) => ok(project ? putKey(k, v) : devtoolsService.saveWorkspaceKey(workspaceId!, k, v)),
    } : {
      start: signIn?.start,
      clear: () => { void signIn?.cancel() },
      reject: (_k: ConnKind, v: string) => (OAUTH_TOKEN_RE.test(v) ? null
        : 'That doesn’t look like a subscription token — it should start with sk-ant-oat01.'),
      save: (_k: ConnKind, v: string) => ok(project ? devtoolsService.putCredentials(projectId!, { claude_oauth_token: v })
        : devtoolsService.saveWorkspaceKey(workspaceId!, 'subscription', v)),
    }
    const then = (p: Promise<unknown>) => p.then(() => reload()).then(() => undefined)
    return {
      scope: project ? { projectId: projectId! } : { workspaceId: workspaceId! },
      ready, error,
      canEdit: project || !!keys?.can_edit,
      held: id => (project ? projectHeld(status, server, id) : workspaceHeld(keys, server, id, acting[id], checks[id])),
      reload,
      transport,
      removeKey: id => then(project
        ? devtoolsService.putCredentials(projectId!, id === 'anthropic' ? { clear: ['anthropic'] } : { provider_keys: { [id]: '' } })
        : devtoolsService.removeWorkspaceKey(workspaceId!, id)),
      signOut: id => then(id === 'openai'
        ? (project ? agentsLocalService.chatgptSignOut(projectId!) : devtoolsService.workspaceChatgptSignOut(workspaceId!))
        : (project ? devtoolsService.putCredentials(projectId!, { clear: ['subscription'] })
          : devtoolsService.removeWorkspaceKey(workspaceId!, 'subscription'))),
      modelAccess: project && status ? {
        value: status.model_access ?? 'subscription',
        set: v => devtoolsService.setModelAccess(projectId!, v).then(() => reload()).then(() => undefined),
      } : undefined,
      check: project ? id => devtoolsService.checkCredential(projectId!, id).then(s => { setStatus(s); cb.current.onStatus?.(s) })
        : keys?.can_edit ? id => devtoolsService.checkWorkspaceKey(workspaceId!, id).then(c => setChecks(prev => ({ ...prev, [id]: c }))) : undefined,
      serverStatus: server,
    }
  }, [projectId, workspaceId, ready, error, status, keys, server, acting, checks, reload])
}
