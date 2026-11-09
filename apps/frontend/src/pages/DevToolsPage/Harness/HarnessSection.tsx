import { useState, useEffect, useCallback } from 'react'
import { Button, Flex, Text } from '@varic/ui'
import { connectedProvidersFrom } from '../../../components/ModelPicker'
import { useConnectProvider } from '../../../components/ConnectProvider'
import { heldProviders, teamServerHeld } from '../../../components/ConnectProvider/held'
import { withTeam, withTeamServer } from '../../../utils/keyLookup'
import { devtoolsService } from '../../../services'
import type { Harness, HarnessInput, HarnessModel, HarnessAgentKey } from '../../../services/devtoolsService'
import type { Draft } from './harnessDefs'
import { AGENTS, draftFromHarness, modelName, myModelHarness, offersMyModel, ownHarnessOn, testedServerModel } from './harnessDefs'
import { LibraryView } from './HarnessLibrary'
import { EditorView } from './HarnessEditor'
import { extractError } from '../../../utils/apiError'

interface HarnessSectionProps {
  /** "Not connected" badges open Settings → AI providers. */
  onOpenProviders?: () => void
  /** null: the WORKSPACE's harness (workspace Settings), which `assign` saves. */
  projectId: number | null
  /** With `projectId` null: whose AI accounts the pickers connect to. */
  workspaceId?: number | null
  /** Saves the pick. Defaults to the project's own harness. */
  assign?: (harnessId: string) => Promise<{ harness_name?: string | null }>
  savedHarnessId: string | null
  onAssigned: (id: string, name: string) => void
  /** The team's default (desktop app): built-ins only, judged against what the team holds. With
   *  nothing held, the section says so and offers `onOpenProviders` instead of an empty list. */
  team?: { providers: string[]; workspace: string }
}

export default function HarnessSection({ projectId, workspaceId = null, assign, savedHarnessId, onAssigned, onOpenProviders, team }: HarnessSectionProps) {
  const [view, setView] = useState<'library' | 'editor'>('library')
  const [data, setData] = useState<{ harnesses: Harness[]; models: HarnessModel[] } | null>(null)
  const [loadError, setLoadError] = useState(false)
  // assignedId = what the project runs (server truth). pendingId = the radio's
  // draft. They start equal; a pick moves only pendingId; a confirmed save moves
  // assignedId. Nothing else may move assignedId — an optimistic badge would
  // claim a harness is running that a failed request never assigned.
  const [assignedId, setAssignedId] = useState<string | null>(savedHarnessId)
  const [pendingId, setPendingId] = useState<string | null>(savedHarnessId)
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [justSaved, setJustSaved] = useState(false)
  // Which providers this project holds credentials for — feeds the pickers'
  // connectedProviders so an unconnected provider's models render disabled with
  // the reason. undefined (loading/failed) = don't filter; the API's
  // RUNNABLE_RUNTIMES + credential checks still backstop a wrong pick.
  const [connectedProviders, setConnectedProviders] = useState<string[] | undefined>(undefined)

  const teamHeld = team ? team.providers.join(',') : null
  useEffect(() => {
    let active = true
    setLoadError(false)
    // The workspace's own list when no project is open: its server's models (My model) are rows
    // only when the list is asked for THIS workspace.
    const list = devtoolsService.listHarnesses(projectId, workspaceId)
    list.then(d => { if (active) setData(d) }).catch(() => { if (active) setLoadError(true) })
    // What the scope holds, My model included (`heldProviders`), and what the team's keys and
    // server cover here (its key sources): keys alone left those models greyed out.
    const providers = teamHeld !== null ? Promise.resolve(teamHeld ? teamHeld.split(',') : []) : projectId !== null
      ? devtoolsService.getCredentialStatus(projectId).then(connectedProvidersFrom)
      : workspaceId !== null
        ? Promise.all([heldProviders(null, workspaceId), list, teamServerHeld(null)])
          .then(([held, d, team]) => withTeam(held, withTeamServer(d.key_sources ?? {}, team)) ?? undefined)
        : null
    providers?.then(p => { if (active) setConnectedProviders(p) })
      .catch(() => { /* stay undefined → unfiltered */ })
    return () => { active = false }
  }, [projectId, workspaceId, teamHeld])

  // ONE connect flow for all five pickers in the editor. Its onConnected feeds the
  // refreshed status straight back into connectedProviders, so a provider connected
  // from a picker becomes selectable in that same picker — no reload, no re-navigate.
  const connect = useConnectProvider({
    projectId,
    workspaceId,
    onProviders: setConnectedProviders,
  })

  // Adopt the loaded assignment once it arrives (getProject resolves after mount).
  // The draft follows it ONLY while it is still untouched — a pick made during
  // the in-flight load must not be snapped back to the server's value under the
  // user's hands.
  useEffect(() => {
    if (savedHarnessId !== null) {
      setAssignedId(prev => (prev === null ? savedHarnessId : prev))
      setPendingId(prev => (prev === null ? savedHarnessId : prev))
    }
  }, [savedHarnessId])

  const refresh = useCallback(
    () => devtoolsService.listHarnesses(projectId, workspaceId).then(setData).catch(e => setError(extractError(e))),
    [projectId, workspaceId],
  )

  const handlePick = useCallback((id: string) => {
    setPendingId(id)
    setJustSaved(false)
    setError(null)
  }, [])

  const handleSave = useCallback(() => {
    if (pendingId === null || pendingId === assignedId) return
    const save = assign ?? (projectId !== null ? (h: string) => devtoolsService.updateProjectHarness(projectId, h) : null)
    if (!save) return
    const id = pendingId
    setSaving(true)
    setError(null)
    save(id)
      .then(p => {
        setAssignedId(id)
        onAssigned(id, p.harness_name ?? data?.harnesses.find(h => h.id === id)?.name ?? '')
        setJustSaved(true)
        setTimeout(() => setJustSaved(false), 2600)
      })
      // The draft SURVIVES a failure: the pick is still what the user wants, the
      // Save button stays live, and the badge still names what is really running.
      .catch(e => setError(extractError(e)))
      .finally(() => setSaving(false))
  }, [projectId, assign, onAssigned, data, pendingId, assignedId])

  const openEditor = useCallback((h: Harness) => {
    setDraft(draftFromHarness(data?.models ?? [], h))
    setError(null)
    setView('editor')
  }, [data])

  const openDuplicate = useCallback((h: Harness) => {
    setDraft(draftFromHarness(data?.models ?? [], h, { duplicate: true }))
    setError(null)
    setView('editor')
  }, [data])

  const openNew = useCallback(() => {
    setDraft({
      id: null,
      name: '',
      description: '',
      worker_model: data?.models[0]?.id ?? '',
      review_model: data?.models[0]?.id ?? '',
      worker_effort: '',
      review_effort: '',
      premap_enabled: true,
      arch_review_enabled: true,
      agent_models: {},
      readOnly: false,
    })
    setError(null)
    setView('editor')
  }, [data])

  const handleDelete = useCallback((h: Harness) => {
    if (h.id === assignedId) {
      setError(`“${h.name}” is assigned to ${projectId === null ? 'this workspace' : 'this project'} — reassign first`)
      return
    }
    setBusy(true)
    setError(null)
    devtoolsService.deleteHarness(projectId, h.id)
      .then(() => {
        // A draft pointing at a row that no longer exists would leave the radio
        // on nothing and Save armed to assign a deleted id. Drop back to what
        // the project is actually running.
        setPendingId(prev => (prev === h.id ? assignedId : prev))
        return refresh()
      })
      .catch(e => setError(extractError(e)))
      .finally(() => setBusy(false))
  }, [assignedId, refresh, projectId])

  const handleSaveDraft = useCallback(() => {
    if (!draft || !draft.name.trim()) return
    const agentModels: Partial<Record<HarnessAgentKey, string>> = {}
    for (const a of AGENTS) {
      const v = draft.agent_models[a.key]
      if (v) agentModels[a.key] = v
    }
    const payload: HarnessInput = {
      name: draft.name,
      description: draft.description,
      worker_model: draft.worker_model,
      review_model: draft.review_model,
      // Always sent — '' clears a stored effort when the slot moved to a model
      // with no thinking levels (omitting the field would keep the stale value).
      worker_effort: draft.worker_effort,
      review_effort: draft.review_effort,
      premap_enabled: draft.premap_enabled,
      arch_review_enabled: draft.arch_review_enabled,
      agent_models: agentModels,
    }
    setBusy(true)
    setError(null)
    const req = draft.id === null
      ? devtoolsService.createHarness(projectId, payload)
      : devtoolsService.updateHarness(projectId, draft.id, payload)
    req
      .then(saved => {
        // Editing the assigned harness renames the left-nav badge too.
        if (saved.id === assignedId) onAssigned(saved.id, saved.name)
        setDraft(null)
        setView('library')
        return refresh()
      })
      .catch(e => setError(extractError(e)))
      .finally(() => setBusy(false))
  }, [draft, assignedId, onAssigned, refresh])

  // "My model" again, from Settings: a harness on the tested server model, picked as the draft
  // so Save assigns it like any other pick. A harness of yours already on that model is
  // picked rather than made twice.
  const served = data ? testedServerModel(data.models) : undefined
  const handleMyModel = useCallback(() => {
    if (!served) return
    const mine = data && ownHarnessOn(data.harnesses, served.id)
    if (mine) { handlePick(mine.id); return }
    setBusy(true)
    setError(null)
    devtoolsService.createHarness(projectId, myModelHarness(served.id, modelName(data!.models, served.id)))
      .then(saved => refresh().then(() => handlePick(saved.id)))
      .catch(e => setError(extractError(e)))
      .finally(() => setBusy(false))
  }, [served, data, projectId, refresh, handlePick])

  const handleCancelDraft = useCallback(() => {
    setDraft(null)
    setError(null)
    setView('library')
  }, [])

  if (loadError) {
    return (
      <Text textStyle="bodySmall" color="danger.solid">
        Couldn{'’'}t load harnesses. Refresh to try again.
      </Text>
    )
  }
  if (team && team.providers.length === 0) {
    return (
      <Flex direction="column" align="flex-start" gap="12px">
        <Text textStyle="bodySmall">Your team has no AI provider yet. Connect one for everyone first.</Text>
        {onOpenProviders && <Button variant="solid" size="sm" onClick={onOpenProviders}>Connect a provider for everyone</Button>}
      </Flex>
    )
  }
  if (data === null) return <Text textStyle="bodySmall" color="fg.muted">Loading…</Text>

  if (view === 'editor' && draft) {
    return (
      <>
        <EditorView
          draft={draft}
          models={data.models}
          connectedProviders={connectedProviders}
          connect={connect}
          busy={busy}
          error={error}
          onChange={setDraft}
          onDuplicate={() => {
            const src = data.harnesses.find(h => h.id === draft.id)
            if (src) openDuplicate(src)
          }}
          onSave={handleSaveDraft}
          onCancel={handleCancelDraft}
        />
        {/* Mounted alongside the editor — the only view with pickers in it. */}
        {connect.dialog}
      </>
    )
  }
  return (
    <LibraryView
      where={team ? team.workspace : projectId === null ? 'this workspace' : 'this project'}
      builtinOnly={!!team}
      harnesses={data.harnesses}
      models={data.models}
      assignedId={assignedId}
      pendingId={pendingId}
      connectedProviders={connectedProviders}
      onConnect={onOpenProviders}
      busy={busy}
      saving={saving}
      justSaved={justSaved}
      error={error}
      onPick={handlePick}
      onSave={handleSave}
      onNew={openNew}
      onMyModel={offersMyModel(served, data.harnesses.find(h => h.id === assignedId)) ? handleMyModel : undefined}
      onOpen={openEditor}
      onDuplicate={openDuplicate}
      onDelete={handleDelete}
    />
  )
}
