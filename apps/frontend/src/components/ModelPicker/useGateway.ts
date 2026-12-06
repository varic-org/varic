// What the picker knows of its gateways (`gateway.ts`), read lazily: whose key pays and whether
// it was refused (when the picker opens, or at once for a value already on a gateway, whose
// closed button says so), the models the workspace used before (on open), and a gateway's own
// list (once, when its pane first shows in the open picker: `load`). Each read is kept for the picker's lifetime and none
// can fail the picker: a read that fails leaves its part out. Whose key pays is one read per scope
// shared by every picker (`gatewayReads`), and what was read for one scope is never shown for another.
//
// The API client is imported when a read is first made, never with the picker: the pure modules
// that share this directory (the catalog's derivations) stay loadable with no client behind them.
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ActingKey, LiveModels, UsedModel } from '../../providers/types'
import { pickActiveWorkspace } from '../../utils/activeWorkspace'
import { gatewayKey, gatewayPick, gatewayProviders, gatewayState, rowText } from './gateway'
import { providersFor } from './gatewayReads'
import type { GatewayState } from './gateway'
import type { ModelPickerProps, ModelSelection } from './types'

export type PickerScope = NonNullable<ModelPickerProps['scope']>

export interface GatewayRow {
  key: string
  provider: string
  state: GatewayState
  /** Why it is not `ok`, in the row's own words. */
  reason: string
  /** The row's words, and whether activating it carries the search into the pane. */
  text: string
  carries: boolean
  selected: boolean
}

export interface GatewayData {
  /** undefined: not answered yet. */
  listing?: LiveModels
  /** null: this picker has no workspace to remember for. */
  used?: UsedModel[] | null
  key?: ActingKey | null
  /** The workspace whose key is named: the team's when its key pays, '' until known. */
  workspace: string
  /** The desktop app: the team's workspace, where "used before" is this computer's own list. */
  here?: string
}

const providersApi = () => import('../../services/providersService').then(m => m.providersService)
const workspaceName = () => import('../../services/devtoolsService')
  .then(m => m.devtoolsService.listWorkspaces()).then(all => pickActiveWorkspace(all)?.name ?? '')

const TEAM_KEY: ActingKey = { whose: 'team', tail: null, refused: false }
const UNAVAILABLE: LiveModels = { models: [], source: 'unavailable', fetched_at: null }

export function useGateway({ value, scope, open, query, usable, runnableRuntimes, only }: {
  value: ModelSelection
  scope?: PickerScope
  open: boolean
  query: string
  /** A login of the provider acts here, and nothing blocks whose key pays ('' when free to). */
  usable: (provider: string) => { connected: boolean; blocked?: string }
  runnableRuntimes?: string[]
  /** The one provider this picker offers (`onlyProvider`): no other gateway has a row. */
  only?: string
}) {
  const providers = useMemo(() => gatewayProviders().filter(p => !only || p === only), [only])
  const pick = useMemo(() => gatewayPick(value), [value.model, value.provider])
  // What was read, with the scope it was read for: another scope's is never shown as this one's.
  const [keysRead, setKeys] = useState<{ scope: string; keys: Record<string, ActingKey | null | undefined>; team: string }>({ scope: '', keys: {}, team: '' })
  const [usedRead, setUsed] = useState<{ scope: string; used: Record<string, UsedModel[]> }>({ scope: '', used: {} })
  const [listings, setListings] = useState<Record<string, LiveModels>>({})
  const [workspace, setWorkspace] = useState('')
  /** What the pane's field holds: it outlives a move to another row and back. */
  const [text, setText] = useState('')
  const asked = useRef<Record<string, boolean>>({})
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  // For the team: its key pays (spent through Varic, so no tail), and it is named as the team.
  const team = scope && 'team' in scope ? scope.team : undefined
  const scopeId = !scope ? '' : 'projectId' in scope ? `p${scope.projectId}` : `${team ? 't' : 'w'}${scope.workspaceId}`
  const keys = team ? Object.fromEntries(providers.map(p => [p, TEAM_KEY])) : keysRead.scope === scopeId ? keysRead.keys : {}
  const used = usedRead.scope === scopeId ? usedRead.used : {}

  // Whose key, and whether it was refused: wanted while closed only by a value on a gateway.
  const wantsKey = providers.length > 0 && !!scope && !team && (open || !!pick)
  useEffect(() => {
    if (!wantsKey) return
    let live = true
    providersFor(scopeId, scope!)
      .then(v => { if (live) setKeys({ scope: scopeId, keys: Object.fromEntries(v.providers.map(p => [p.id, p.key])), team: v.team_workspace?.name ?? '' }) })
      .catch(() => {})
    return () => { live = false }
  }, [wantsKey, scopeId, open])

  useEffect(() => {
    if (!open || !providers.length || !scope) return
    let live = true
    const mine = (prev: typeof usedRead) => (prev.scope === scopeId ? prev.used : {})
    for (const p of providers) {
      providersApi().then(api => api.used(p, scope))
        .then(rows => { if (live) setUsed(prev => ({ scope: scopeId, used: { ...mine(prev), [p]: rows } })) })
        .catch(() => { if (live) setUsed(prev => ({ scope: scopeId, used: { ...mine(prev), [p]: mine(prev)[p] ?? [] } })) })
    }
    workspaceName().then(name => { if (live) setWorkspace(name) }).catch(() => {})
    return () => { live = false }
  }, [open, scopeId])

  // The gateway's list, once, when its pane first shows: a list that could not be read is asked
  // for again on the next open (the pane asks on each one: `GatewayPane`).
  useEffect(() => {
    if (!open) for (const p of providers) if (listings[p]?.source === 'unavailable') asked.current[p] = false
  }, [open])
  const load = (provider: string) => {
    if (asked.current[provider]) return
    asked.current[provider] = true
    setListings(prev => Object.fromEntries(Object.entries(prev).filter(([p]) => p !== provider)))
    const put = (l: LiveModels) => { if (mounted.current) setListings(prev => ({ ...prev, [provider]: l })) }
    providersApi().then(api => api.models(provider)).then(put).catch(() => put(UNAVAILABLE))
  }

  const rows: GatewayRow[] = providers.flatMap(provider => {
    const { state, reason } = gatewayState(provider, { ...usable(provider), runnableRuntimes, key: keys[provider] })
    const { text: words, carries } = rowText(provider, query)
    // A gateway that cannot be used here is found by its name, never offered as a place to search.
    if (state !== 'ok' && carries) return []
    return [{ key: gatewayKey(provider), provider, state, reason, text: words, carries, selected: pick?.provider === provider }]
  })
  const stateOf = (provider: string): GatewayState =>
    gatewayState(provider, { ...usable(provider), runnableRuntimes, key: keys[provider] }).state
  // In the desktop app the team is the HOSTED workspace (`team_workspace`), never this computer's
  // own record of it; what was used before is this computer's list.
  const hosted = !team && keysRead.scope === scopeId ? keysRead.team : ''
  const data = (provider: string): GatewayData => ({
    listing: listings[provider], key: keys[provider], workspace: team ?? (hosted || workspace), here: hosted,
    used: scope ? used[provider] : null,
  })
  return { pick, rows, data, stateOf, load, text, setText, alone: !!only && providers.includes(only) }
}
