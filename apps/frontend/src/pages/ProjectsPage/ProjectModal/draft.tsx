// The create wizard as a place to connect providers: the one connect list
// (`components/ConnectProvider`) drawn over what this form holds until Create. Nothing is stored
// here — a key or token is held on its lane, a sign-in is parked in the shell, a server is tested
// and kept — and Create carries it all (`state.tsx`).
import { useMemo } from 'react'
import type { ProviderTarget } from '../../../components/ConnectProvider'
import { NOTHING } from '../../../components/ConnectProvider/target'
import { credRejection, rowDelivers } from '../../../components/ProviderConnections'
import type { ConnTransport, ProviderConnectionsState } from '../../../hooks/useProviderConnections'
import type { ConnRow } from '../../../types/providers'
import { REGISTRY } from '../../../providers/registry'
import type { ProviderId } from '../../../providers/types'
import type { CreateClaudeAccess } from './claudeChoice'
import { MyModelFields } from './MyModelFields'
import type { MyModelState } from './myModel'
import { useConnTransport } from './transport'

const host = (url: string) => url.replace(/^https?:\/\//, '').replace(/\/.*$/, '')

/** Put `id`'s row on `lane` as `row` says: what the connect dialog hands the wizard to hold. */
const hold = (lane: ProviderConnectionsState, id: string, row: Partial<ConnRow>) =>
  lane.setRows(rs => [...rs.filter(r => r.kind !== id), { kind: id, status: 'staged', warning: null, ...row } as ConnRow])

export function useDraftTarget({ isCloudFlow, conn, claude, myModel, disabled, workspaceServer = '', teamShown = false }: {
  isCloudFlow: boolean
  /** The server the workspace already has (`useWorkspaceServer`): shown as connected from it. */
  workspaceServer?: string
  /** The team's own line is drawn beside this one: what the team holds is said there, not here. */
  teamShown?: boolean
  conn: ProviderConnectionsState
  claude: CreateClaudeAccess
  myModel: MyModelState
  disabled: boolean
}): ProviderTarget {
  const parked = useConnTransport(isCloudFlow)
  return useMemo(() => {
    const laneOf = (id: string, method: 'api_key' | 'subscription') => (id === 'anthropic' ? claude.lanes[method] : conn)
    // The connect dialog's machine for this form: a key or token is HELD on its lane until Create;
    // a sign-in is parked in the shell (`parked.start`) and the lane marks it connected.
    const transport = (method: 'api_key' | 'subscription'): ConnTransport => ({
      reject: (k, v) => credRejection(k, v, method === 'subscription' ? false : k === 'anthropic' || isCloudFlow),
      save: async (k, v) => { hold(laneOf(k, method), k, { status: 'token', token: v }); return { ok: true } },
      start: method === 'subscription' && parked.start ? async k => {
        const res = await parked.start!(k)
        if (res.ok) hold(laneOf(k, method), k, { status: 'connected' })
        return res
      } : undefined,
    })
    const teams = (id: string) => teamShown && claude.teamProviders.includes(id)
    const held = (id: ProviderId) => {
      if (id === 'endpoint') {
        if (myModel.payload) return { ...NOTHING, server: host(myModel.payload.base_url) }
        return { ...NOTHING, server: workspaceServer ? host(workspaceServer) : '', inherited: !!workspaceServer }
      }
      if (id === 'anthropic') {
        const here = claude.held.filter(a => !(a === 'api_key' && teams(id)))
        const ws = here.length > 0 && !claude.own.api_key && !claude.own.subscription
        return { ...NOTHING, key: claude.own.api_key || here.includes('api_key'),
          plan: claude.own.subscription || here.includes('subscription'), inherited: ws }
      }
      const row = conn.rows.find(r => r.kind === id)
      const own = !!row && rowDelivers(row, true)
      const ws = claude.heldProviders.includes(id) && !teams(id)
      return { ...NOTHING, key: own || ws, inherited: ws && !own }
    }
    return {
      scope: { local: !isCloudFlow },
      draft: true,
      ready: true,
      error: '',
      canEdit: !disabled,
      held,
      reload: () => Promise.resolve(REGISTRY.map(p => p.id).filter(id => { const h = held(id); return h.key || h.plan || !!h.server })),
      transport,
      removeKey: id => Promise.resolve(id === 'endpoint' ? myModel.reset() : id === 'anthropic' ? claude.lanes.api_key.remove(id) : conn.remove(id)),
      signOut: id => Promise.resolve(claude.lanes.subscription.remove(id)),
      serverFields: <MyModelFields state={myModel} disabled={disabled} cloud={isCloudFlow} />,
    }
  }, [isCloudFlow, conn, claude, myModel, disabled, workspaceServer, parked, teamShown])
}
