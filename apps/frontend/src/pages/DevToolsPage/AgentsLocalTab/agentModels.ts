// What THE model picker (`components/ModelPicker`) is fed for an agent: AI Chat's list for the same
// scope -- the same catalog (`listModels`), the same held providers (`heldProviders`) and the same "whose key pays" groups. The agent adds its own rules on top: in the
// cloud a sign-in does not count, a model on its own server runs only once it passed Test server
// (the catalog marks it), nothing is preselected (but a blank new agent starts on the scope's model, else the first ready one, `prefill`), and there is no "provider default" row: every
// choice names a model (R740). Picking a model picks its provider; a typed
// id carries the provider the person named. The agent form, the template sheet, the composer and
// "Try another model" all render `<ModelPicker {...useAgentModelPicker(…)} />`.
import { useEffect, useState } from 'react'
import type { ModelPickerProps } from '../../../components/ModelPicker'
import { UNTESTED } from '../../../components/ModelPicker/catalog'
import { splitTyped } from '../../../components/ModelPicker/typedId'
import { toCatalogModels } from '../../../components/modelCatalog'
import type { CatalogModel } from '../../../components/modelCatalog'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import { heldProviders } from '../../../components/ConnectProvider/held'
import { providerDef } from '../../../providers/registry'
import { devtoolsService } from '../../../services'
import { onBox } from '../../../services/agentsLocalService'
import type { AgentScope } from '../../../services/agentsLocalTypes'
import { sourceLabels } from '../../../utils/keyLookup'
import type { SourceLabel } from '../../../utils/keyLookup'
import { fresh, peek } from './agentsCache'
import { scopeKey } from './agentScope'

export interface AgentPick { provider: string; model: string; effort: string }
type Listed = { all: CatalogModel[]; model: string; connected: string[] | null | undefined; sources: Record<string, SourceLabel> }
const LOADING: Listed = { all: [], model: '', connected: null, sources: {} }

interface AgentModelsArgs {
  scope: AgentScope
  /** The scope AI Chat would read: the agent's project, else its workspace. */
  projectId: number | null
  workspaceId: number | null
  value: AgentPick
  onChange: (pick: AgentPick) => void
  /** Only this provider's models ("Try another model" retries on the same login). */
  lockProvider?: boolean
  disabled?: boolean
  size?: 'sm' | 'md'
  /** Bumped to ask the server again. */
  reload?: number
  connect?: ProviderConnect
  /** False while the picker is not drawn: nothing is fetched. */
  enabled?: boolean
  /** With no model yet, pick the scope's model, else the first connected model, whose provider
   *  this says is ready (a blank new agent starts on a named model, R740). It is told whether
   *  the model asked about is the scope's own. */
  prefill?: (provider: string, scopes: boolean) => boolean
  /** Told instead of `onChange` when the model was picked by `prefill`, not by a person. */
  onPrefill?: (pick: AgentPick) => void
}

/** Pi's thinking levels, for a model on the user's own server that Test server saw think
 *  (`endpoint_rows.THINKS`). Medium is what such a model does when nothing is sent. */
export const PI_THINKING = ['off', 'low', 'medium', 'high']
export const withThinking = (m: CatalogModel): CatalogModel => m.capabilities.includes('thinks')
  ? { ...m, reasoning_levels: PI_THINKING, default_reasoning_level: 'medium' } : m

/** AI Chat's model list for a scope, with an agent's rule on sign-ins (`signIns`). */
export async function agentChoices(projectId: number | null, workspaceId: number | null, signIns: boolean): Promise<Listed> {
  const [list, held] = await Promise.all([
    devtoolsService.listModels(projectId, workspaceId),
    heldProviders(projectId, workspaceId, signIns).catch(() => undefined),
  ])
  return { all: toCatalogModels(list.models).map(withThinking), model: list.model, connected: held,
    sources: sourceLabels(list.key_sources ?? {}, { hosted: onBox(), held }) }
}

export function useAgentModelPicker({ scope, projectId, workspaceId, value, onChange, lockProvider, disabled, size = 'sm',
  reload = 0, connect, enabled = true, prefill, onPrefill = onChange }: AgentModelsArgs): ModelPickerProps {
  // Read fresh on every mount: a Claude connected elsewhere shows.
  const key = `choices:${scopeKey(scope)}:${projectId ?? ''}:${workspaceId ?? ''}`
  // Kept with the place it lists: moved to another project, the old list is never this one's.
  const [got, setGot] = useState<{ key: string; list: Listed } | null>(null)
  const list = got?.key === key ? got.list : peek<Listed>(key) ?? LOADING
  useEffect(() => {
    if (!enabled) return
    let live = true
    const load = () => agentChoices(projectId, workspaceId, !onBox())
    void fresh(key, load).then(l => { if (live) setGot({ key, list: l }) }).catch(() => {})
    return () => { live = false }
  }, [key, reload, enabled])
  const all = lockProvider ? list.all.filter(m => m.provider === value.provider) : list.all
  // A gateway lists no models: locked to one, the picker is its one row, where another is typed.
  const gateway = !!lockProvider && !!providerDef(value.provider)?.live_models && list.connected !== null
  const byId = new Map(all.map(m => [m.id, m]))
  // A row of a provider's own namespace (`endpoint/<name>`) is the agent's provider + bare name.
  const own = (m: CatalogModel) => m.id.startsWith(`${m.provider}/`) ? m.id.slice(m.provider.length + 1) : m.id
  const shownId = byId.has(`${value.provider}/${value.model}`) ? `${value.provider}/${value.model}` : value.model
  // Pi's CLI needs a model: an agent on a Pi provider with none gets that provider's first model
  // it may run (one on its own server that has not passed Test server is skipped). Never a vendor.
  const pi = providerDef(value.provider)?.harness === 'pi'
  const first = all.find(m => m.provider === value.provider && !m.capabilities.includes(UNTESTED))
  useEffect(() => {
    if (enabled && pi && !value.model && first && !disabled) onChange({ ...value, model: own(first) })
  }, [pi, value.model, first?.id, disabled, enabled])
  // The scope's model, else the first ready one; its provider's, when one is already set (the
  // only login here).
  const fits = (provider: string, scopes: boolean) => (value.provider ? provider === value.provider : !!list.connected?.includes(provider))
    && !!prefill?.(provider, scopes)
  const row = [...all.filter(m => m.id === list.model), ...all].find(m => fits(m.provider, m.id === list.model) && !m.capabilities.includes(UNTESTED))
  // The scope's model may be one no list holds: a gateway's, or a typed id.
  const typed = byId.has(list.model) ? null : splitTyped(list.model)
  const ready = !prefill || value.model ? undefined
    : typed && fits(typed.provider, true) ? { provider: typed.provider, model: typed.id }
      : row && { provider: row.provider, model: own(row) }
  useEffect(() => {
    if (enabled && ready && !disabled) onPrefill({ ...ready, effort: '' })
  }, [ready?.provider, ready?.model, disabled, enabled])
  return { size, models: all, ariaLabel: 'Model', disabled: disabled || (!all.length && !gateway), connect,
    onlyProvider: lockProvider ? value.provider : undefined,
    connectedProviders: list.connected, providerSources: list.sources,
    scope: projectId !== null ? { projectId } : workspaceId !== null ? { workspaceId } : undefined,
    value: { model: shownId, ...(value.effort ? { effort: value.effort } : {}), ...(value.provider ? { provider: value.provider } : {}) },
    // An agent keeps a typed id's vendor in its own `provider` and the vendor's id as its model.
    onChange: sel => {
      const row = byId.get(sel.model)
      onChange({ provider: sel.provider ?? row?.provider ?? value.provider,
        model: sel.provider ? sel.model.slice(sel.provider.length + 1) : row ? own(row) : sel.model,
        effort: sel.model ? sel.effort ?? '' : '' })
    } }
}
