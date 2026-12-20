// How a project not yet created pays for Claude. Nothing is stored here: the choice and whichever
// credential goes with it ride out on Create. A sign-in parks its token in the shell (it never
// reaches this page); a pasted value is held on its lane until then. The lanes are drawn by
// Claude's card in the one connect list (`draft.ts`); the last one filled is the choice.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useProviderConnections } from '../../../hooks/useProviderConnections'
import type { ConnTransport, ProviderConnectionsState } from '../../../hooks/useProviderConnections'
import { credRejection, payloadCredential, rowDelivers } from '../../../components/ProviderConnections'
import { ACCESSES, createDefault, subscriptionUnavailable, workspaceAccesses } from '../../../components/ClaudeAccess/claudeAccess'
import type { Access } from '../../../components/ClaudeAccess/claudeAccess'
import { devtoolsService } from '../../../services/devtoolsService'
import type { ModelAccessOptions } from '../../../services/devtoolsService'
import type { ConnRow } from '../../../types/providers'
import { pickActiveWorkspace } from '../../../utils/activeWorkspace'
import { useConnTransport } from './transport'

const STAGED: ConnRow[] = [{ kind: 'anthropic', status: 'staged', warning: null }]
const holds = (r: ConnRow | undefined) => r?.status === 'connected' || r?.status === 'token'

export interface CreateClaudeAccess {
  lanes: Record<Access, ProviderConnectionsState>
  /** What the workspace already holds, which a project created with none of its own spends. */
  held: Access[]
  /** Every provider a project created here has a key for, by name: the workspace's own. */
  heldProviders: string[]
  /** What Create sends: the choice, and the chosen option's credential if one is held here. */
  payload: { modelAccess: Access; anthropicKey?: string; oauthToken?: string }
  /** The project will have the chosen option's credential the moment it exists. */
  delivers: boolean
  /** The project holds a Claude key or token of its own (`delivers`, not the workspace's). */
  own: { api_key: boolean; subscription: boolean }
  /** The workspace a create lands in, read with `held`: where "Use this AI for the whole
   *  workspace" stores it, by name. Null until read, or with none to land in. */
  workspace: { id: number; name: string } | null
  reset: () => void
}

export function useCreateClaudeAccess({ isOpen, isCloudFlow }: { isOpen: boolean; isCloudFlow: boolean }): CreateClaudeAccess {
  const [picked, setPicked] = useState<Access | null>(null)
  // Whether a subscription may be chosen in this workspace, asked of the server.
  const [options, setOptions] = useState<ModelAccessOptions | null>(null)
  useEffect(() => {
    setOptions(null)
    if (!isOpen) return
    let live = true
    devtoolsService.getModelAccessOptions().then(o => { if (live) setOptions(o) }).catch(() => {})
    return () => { live = false }
  }, [isOpen])
  const [held, setHeld] = useState<Access[]>([])
  const [heldProviders, setHeldProviders] = useState<string[]>([])
  const [workspace, setWorkspace] = useState<{ id: number; name: string } | null>(null)
  useEffect(() => {
    setHeld([])
    setHeldProviders([])
    setWorkspace(null)
    if (!isOpen) return
    let live = true
    devtoolsService.listWorkspaces()
      .then(ws => {
        const active = pickActiveWorkspace(ws)
        if (live && active) setWorkspace({ id: active.id, name: active.name })
        return active ? devtoolsService.getWorkspaceKeys(active.id) : null
      })
      .then(got => {
        if (!live) return
        const own = (got?.keys ?? []).map(k => k.provider)
        setHeld(workspaceAccesses({ keys: own.map(provider => ({ provider })) }))
        setHeldProviders(own)
      })
      .catch(() => {})
    return () => { live = false }
  }, [isOpen])

  const parked = useConnTransport(isCloudFlow)
  const tokenTransport = useMemo<ConnTransport>(() => ({ ...parked, reject: (kind, v) => credRejection(kind, v, false) }), [parked])
  const keyTransport = useMemo<ConnTransport>(() => ({ reject: (kind, v) => credRejection(kind, v, true) }), [])
  const lanes = {
    subscription: useProviderConnections(tokenTransport, STAGED),
    api_key: useProviderConnections(keyTransport, STAGED),
  }
  const tokenRow = lanes.subscription.rows[0]
  const keyRow = lanes.api_key.rows[0]
  // The lane filled last is the choice; a choice whose lane was emptied again (Sign out, Remove)
  // moves to the lane still holding one, else back to the default.
  const filled = { subscription: holds(tokenRow), api_key: holds(keyRow) }
  const was = useRef(filled)
  useEffect(() => {
    const fresh = ACCESSES.find(opt => filled[opt] && !was.current[opt])
    was.current = filled
    if (fresh) setPicked(fresh)
    else if (picked && !filled[picked]) setPicked(ACCESSES.find(opt => filled[opt]) ?? null)
  })

  const unavailable = subscriptionUnavailable(options) ?? (isCloudFlow ? 'cloud' : '')
  const value: Access = unavailable ? 'api_key' : picked ?? createDefault(isCloudFlow, held)
  const oauthToken = payloadCredential(tokenRow, false) || undefined
  const anthropicKey = payloadCredential(keyRow, true) || undefined
  const own = { subscription: tokenRow ? rowDelivers(tokenRow, false) : false, api_key: Boolean(anthropicKey) }

  return {
    lanes,
    held,
    heldProviders,
    own,
    workspace,
    payload: value === 'subscription' ? { modelAccess: value, oauthToken } : { modelAccess: value, anthropicKey },
    delivers: held.includes(value) || own[value],
    reset: () => {
      setPicked(null)
      lanes.subscription.setRows(STAGED)
      lanes.api_key.setRows(STAGED)
    },
  }
}
