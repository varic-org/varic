// Everything the create/edit modal knows: state, derived values, effects and handlers.
// The whole hook run of the original component moved here as ONE contiguous block, in
// order, so the sequence React sees is unchanged. `.tsx` because aiChoices builds a
// Badge element for the "Not connected" end label.
import { useState, useEffect, useMemo, useRef } from 'react'
import { Badge } from '@varic/ui'
import { parseEnv, toSaveEnv } from '../../../utils/appEnv'
import { devtoolsService } from '../../../services/devtoolsService'
import type { ModelEntry } from '../../../services/devtoolsService'
import { toCatalogModels } from '../../../components/modelCatalog'
import { payloadCredential, rowDelivers } from '../../../components/ProviderConnections'
import type { ConnRow } from '../../../types/providers'
import { providerLabel } from '../../../providers/registry'
import { useProviderConnections } from '../../../hooks/useProviderConnections'
import { hasDesktopBridge } from './types'
import type { ProjectModalProps } from './types'
import { useConnTransport } from './transport'
import { useCreateClaudeAccess } from './claudeChoice'
import { useRepoPick } from './RepositoryStep'
import { canLeaveProjectStep, canLeaveRepoStep, canSubmit, createSteps } from './stepGate'
import { MY_MODEL, accessNotice, aiItems, chosenModel, connectedVendors, followed, laneKinds, missingLanes, picksModel, startingModel } from './aiLane'
import { AI_SCOPE_DEFAULT, draftHoldsAi } from './aiScope'
import type { AiScope } from './aiScope'
import { useDraftTarget } from './draft'
import { useMyModel } from './myModel'
import { useReplacedServer, useWorkspaceServer } from './replacedServer'

function useProjectModalState({ isOpen, onSubmit, initialValues }: ProjectModalProps) {
  const [name, setName] = useState('')
  const [nameTouched, setNameTouched] = useState(false)
  const [rulebookEnabled, setRulebookEnabled] = useState(true)
  // The provider the project's AI runs on. `touched` exists because the picker auto-follows the
  // first provider you connect — but must stop the moment you make the choice yourself, or
  // connecting a second vendor would silently overwrite your intent.
  const [aiChoice, setAiChoice] = useState('')
  const [aiTouched, setAiTouched] = useState(false)
  // The project's model, on the chosen provider; '' until one is picked.
  const [model, setModel] = useState('')
  // Whose the AI connected here is (`aiScope.ts`): the workspace's unless the user says this
  // project only. Asked once the draft holds one.
  const [aiScope, setAiScope] = useState<AiScope>(AI_SCOPE_DEFAULT)
  const [catalog, setCatalog] = useState<ModelEntry[]>([])
  const [catalogFailed, setCatalogFailed] = useState(false)
  // 5e: the chosen project folder + its validation, picked via a SEPARATE control
  // (not on Create). folderIsGit gates the Create button. submitError renders the
  // create failure INLINE in the modal instead of leaking to the page.
  const [folderPath, setFolderPath] = useState<string | null>(null)
  const [folderIsGit, setFolderIsGit] = useState(false)
  // A non-repo folder is an OFFER, not an error: we can init one in place. Only a
  // failed init turns the field red.
  const [gitInitState, setGitInitState] = useState<'idle' | 'running' | 'done' | 'error'>('idle')
  const [gitInitError, setGitInitError] = useState<string | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  // Optional per-project app-env, pasted as KEY=VALUE lines.
  const [appEnvText, setAppEnvText] = useState('')
  // Create-mode wizard position.
  const [stepIdx, setStepIdx] = useState(0)
  // The offer card unmounts on a successful init while focus is inside it — park
  // focus on Next instead of letting it drop to <body>.
  const nextButtonRef = useRef<HTMLButtonElement>(null)
  const nameInputRef = useRef<HTMLInputElement>(null)
  // The modal stays mounted across close/reopen and initGitRepo can't be cancelled,
  // so a resolve that lands after Esc would otherwise write "✓ Initialized" onto a
  // fresh modal with no folder picked. Only the newest request may touch state.
  const initReqRef = useRef(0)

  const isEditMode = !!initialValues
  // A personal workspace in the app: the native folder picker supplies the repo; no GitHub
  // fields. A team workspace picks a repository instead. (Edit mode has its own single panel.)
  const isDesktopLocal = !isEditMode && hasDesktopBridge
  const isCloudFlow = !isDesktopLocal

  const connTransport = useConnTransport(isCloudFlow)
  // The catalog, fetched WITHOUT a project id — there is no project yet. Asked on every open of
  // the create wizard: Create is held until a model is chosen, so a list that failed once must
  // be askable again, and reopening is how.
  useEffect(() => {
    if (!isOpen || isEditMode) return
    let alive = true
    setCatalogFailed(false)
    devtoolsService.listModels(null)
      .then((d) => { if (alive) setCatalog(d.models) })
      .catch(() => { if (alive) setCatalogFailed(true) })
    return () => { alive = false }
  }, [isOpen, isEditMode])

  const conn = useProviderConnections(connTransport)
  const { rows: conns, setRows: setConns } = conn
  // How the project pays for Claude. Claude is not in `conns` at all: the list keeps the
  // other providers. (`submitting` is declared above; hooks stay in order.)
  const claude = useCreateClaudeAccess({ isOpen, isCloudFlow })
  // "My model": a server the user runs, tested here and stored on the project after create.
  const myModel = useMyModel()
  // Stored with the project when it is the AI, or when its address was filled in.
  const showMyModel = aiChoice === MY_MODEL || myModel.url.trim() !== ''
  // Every provider, connected in the one list, held here until Create.
  const workspaceServer = useWorkspaceServer(claude.workspace?.id)
  const draft = useDraftTarget({ isCloudFlow, conn, claude, myModel, disabled: submitting, workspaceServer })

  // The repository, picked from the workspace's GitHub. The modal stays mounted across close
  // and reopen, so it asks only while open; the Local flow takes its repo from the folder.
  const repo = useRepoPick(isOpen && isCloudFlow && !isEditMode)

  // Name validation
  const isNameEmpty = name.trim().length === 0
  // Touched means TYPED, not blurred: the autofocused input blurs with nothing typed (focus
  // leaving it, a click elsewhere), which painted "required" before the user did anything.
  const nameError = nameTouched && isNameEmpty

  const folderBasename = folderPath?.split(/[/\\]/).filter(Boolean).pop() ?? ''

  // Every provider key this modal will hand to Create, {provider: key}. Cloud only —
  // desktop seals its credentials in MAIN and never routes them through here.
  const providerKeys: Record<string, string> = {}
  for (const r of conns) {
    const v = r.kind === 'anthropic' ? '' : payloadCredential(r, true)
    if (v) providerKeys[r.kind] = v
  }
  // Will this row hand Create a credential? Answered by `rowDelivers` rather than
  // re-derived here: this predicate draws the "added but not set up" warning and the
  // AI picker's connected vendors, and when it disagreed with what the payload
  // actually carried, the screen said connected about a key that was never sent.
  const willDeliver = (r: ConnRow) => rowDelivers(r, true)
  // Which vendors this form will actually deliver a credential for. A provider
  // that is not connected can still be CHOSEN — the row just says so —
  // because forbidding it would hide the option that explains what to connect.
  const connectedProviders = useMemo(() => {
    return connectedVendors(conns.filter(willDeliver).map(r => r.kind), claude.delivers, claude.heldProviders)
  }, [conns, willDeliver, claude.delivers, claude.heldProviders])

  // The list (`aiLane.aiItems`): the vendors and the gateways, connected first; then "My model".
  const aiChoices = useMemo(() => aiItems(connectedProviders).map(({ connected, ...item }) => ({
    ...item, endLabel: connected ? undefined : <Badge tone="warning">Not connected</Badge>,
  })), [connectedProviders])

  // FOLLOW the first provider connected — until the human picks for themselves.
  // After that their choice is final: connecting a second vendor must never
  // silently re-point the project, which is exactly what used to happen.
  useEffect(() => {
    if (aiTouched || isEditMode) return
    const match = followed(connectedProviders)
    if (match && match !== aiChoice) setAiChoice(match)
  }, [connectedProviders, aiTouched, aiChoice, isEditMode])

  // A vendor chosen: its model opens on the balanced row until the person picks another of its
  // own. A gateway starts with none (its models are typed); My model's is the tested one.
  useEffect(() => {
    if (isEditMode || picksModel(aiChoice) || aiChoice === MY_MODEL) return
    if (catalog.some(m => m.id === model && m.provider === aiChoice)) return
    setModel(startingModel(catalog, aiChoice))
  }, [aiChoice, catalog, model, isEditMode])
  const catalogRows = useMemo(() => toCatalogModels(catalog), [catalog])

  // The chosen AI's credential lane (`aiLane.ts`), the only access Configure draws.
  const aiLanes = laneKinds(aiChoice ? [aiChoice] : [])
  // My model's is the one the run actually TESTED: with the field left empty, Test server picks
  // the server's first chat model, and that is the one that passed.
  const served = aiChoice === MY_MODEL && myModel.payload
    ? (myModel.payload.model || myModel.checks.run?.tested_model || '').trim() : ''
  const chosen = chosenModel(aiChoice, served, model, catalog)
  const gatewayModel = picksModel(aiChoice) ? chosen : ''
  // Rows the user started but never finished, for a provider the chosen AI does not need. These
  // WARN, they don't block: silently dropping a key someone began to add is worse.
  const unfinished = conns.filter(r => !aiLanes.includes(r.kind) && r.status !== 'staged' && !willDeliver(r))
  // About the choice itself: none made (Create is held), or the chosen AI has no credential
  // yet. A ChatGPT project is not warned about a Claude it does not use.
  const aiNotice = isEditMode ? null : accessNotice({
    choice: aiChoice, listFailed: catalogFailed, missing: missingLanes(aiLanes, connectedProviders).map(providerLabel),
    needsModel: picksModel(aiChoice) && !chosen ? providerLabel(aiChoice) : undefined,
  })
  // Something to place: a credential this draft holds of its own, or its tested server.
  // A workspace-wide My model replaces the workspace's server: said, never silent.
  const replacesServer = useReplacedServer(claude.workspace?.id, myModel.payload?.base_url ?? '', !!myModel.payload)
  const holdsAi = draftHoldsAi({ keys: conns.some(willDeliver), claudeOwn: claude.own, server: !!myModel.payload, model: !!gatewayModel })

  // Parse the optional app-env paste for the live reserved-warning / error hint.
  const envParsed = useMemo(() => parseEnv(appEnvText), [appEnvText])

  // Both gates come from one leaf, so a step can never end up harder to leave than the
  // form is to submit — see `stepGate.ts` for why that asymmetry is the failure to fear.
  const gate = {
    isNameEmpty,
    isDesktopLocal,
    folderReady: !!folderPath && folderIsGit,
    repoReady: repo.ready,
    envInvalid: !!envParsed.error,
    modelMissing: !isEditMode && !chosen,
    serverUnready: showMyModel && !myModel.payload,
  }
  const isValid = isEditMode ? !isNameEmpty : canSubmit(gate)

  const steps = createSteps(isDesktopLocal)
  const currentStep = steps[stepIdx]
  const isLastStep = stepIdx === steps.length - 1

  // Gate Next on the fields the current step draws.
  const canAdvance = currentStep === 'Project' ? canLeaveProjectStep(gate)
    : currentStep === 'Repository' ? canLeaveRepoStep(gate) : true

  useEffect(() => {
    setName(initialValues ? initialValues.name : '')
    // Reset touched states and credential fields when modal opens/closes
    setNameTouched(false)
    setRulebookEnabled(true)
    setAiChoice('')
    setAiTouched(false)
    setModel('')
    setAiScope(AI_SCOPE_DEFAULT)
    setConns([])
    claude.reset()
    // Closing (✕ included) stops a Test server run still going and clears My model (G5).
    myModel.reset()
    setFolderPath(null)
    setFolderIsGit(false)
    setGitInitState('idle')
    setGitInitError(null)
    initReqRef.current++          // orphan any init still in flight from a prior open
    setSubmitError(null)
    setSubmitting(false)
    setAppEnvText('')
    setStepIdx(0)
  }, [initialValues, isOpen])

  // When the modal closes WITHOUT creating, drop any captured-but-unused token
  // from the MAIN pending slot (also aborts an in-flight generate). On Create the
  // slot is consumed by add-project, so closing-after-create is a harmless no-op.
  useEffect(() => {
    if (!isOpen && window.varic?.cancelPendingToken) {
      window.varic.cancelPendingToken()
    }
  }, [isOpen])

  // On a successful init the offer card unmounts with focus inside it — park focus
  // somewhere real instead of letting it drop to <body>. Runs in an effect, not the
  // click handler, because folderIsGit hasn't rendered yet when the handler returns.
  // Next is still disabled when the name is empty, and .focus() on a disabled button
  // is a no-op, so in that case send focus to the field that's actually blocking.
  useEffect(() => {
    if (gitInitState !== 'done') return
    const next = nextButtonRef.current
    if (next && !next.disabled) next.focus()
    else nameInputRef.current?.focus()
  }, [gitInitState])

  // 5e: open the native folder picker + validate ON SELECTION (not on Create).
  const handlePickFolder = () => {
    if (!window.varic?.pickProjectFolder) return
    setSubmitError(null)
    setGitInitState('idle'); setGitInitError(null)
    initReqRef.current++
    window.varic.pickProjectFolder()
      .then(res => {
        if (res.canceled) return                       // keep the prior selection
        setFolderPath(res.path || null)
        setFolderIsGit(!!res.isGitRepo)
      })
      .catch(() => { setFolderPath(null); setFolderIsGit(false) })
  }

  // Non-repo folder → init one in place (git init + one empty commit). The empty
  // commit is required: a bare init leaves HEAD unborn and add-project would then
  // fail default-branch detection at the last click of the wizard.
  const handleInitGit = () => {
    if (!folderPath || !window.varic?.initGitRepo) return
    const req = ++initReqRef.current
    setGitInitState('running'); setGitInitError(null)
    window.varic.initGitRepo(folderPath)
      .then(res => {
        if (req !== initReqRef.current) return          // modal closed / folder changed
        if (!res.ok) {
          setGitInitState('error')
          setGitInitError(res.error || 'Unknown git error.')
          return
        }
        setFolderIsGit(true)
        setGitInitState('done')
      })
      .catch(() => {
        if (req !== initReqRef.current) return
        setGitInitState('error')
        setGitInitError('Unknown git error.')
      })
  }

  const handleSubmit = () => {
    if (!isValid || submitting) return
    setSubmitError(null); setSubmitting(true)
    const envDict = toSaveEnv(envParsed)
    // How to pay for Claude is sent only where Claude is in play: the AI runs on it, or a Claude
    // credential was added in the list (beside My model, say). Otherwise nothing about Claude.
    const claudeDrawn = aiLanes.includes('anthropic') || !!(claude.payload.anthropicKey || claude.payload.oauthToken)
    Promise.resolve(onSubmit(
      name,
      isCloudFlow ? repo.pick : '',
      claude.payload.anthropicKey,
      // Cloud asks neither question (R426): a cloud project always gets both.
      isCloudFlow ? true : rulebookEnabled,
      chosen || undefined,
      claude.payload.oauthToken,
      folderPath || undefined,
      Object.keys(envDict).length > 0 ? envDict : undefined,
      Object.keys(providerKeys).length > 0 ? providerKeys : undefined,
      // Asked of nobody: a create starts no setup. It starts from How to run's chooser.
      true,
      claudeDrawn ? claude.payload.modelAccess : undefined,
      showMyModel ? myModel.payload ?? undefined : undefined,
      holdsAi ? aiScope : 'project',
      holdsAi && aiScope === 'workspace' ? claude.workspace?.id : undefined,
    ))
      .then(res => {
        // On failure the modal STAYS OPEN and shows the error inline (the parent no
        // longer routes it to the page). On success the parent closes the modal.
        if (res && res.ok === false) setSubmitError(res.error || 'Failed to create project.')
      })
      .catch(() => setSubmitError('Failed to create project.'))
      .finally(() => setSubmitting(false))
  }

  const openExternal = (url: string) =>
    window.varic ? window.varic.openExternal(url) : window.open(url, '_blank')

  return {
    name, setName, setNameTouched, repo, rulebookEnabled, setRulebookEnabled,
    aiChoice, setAiChoice, setAiTouched, model, setModel, catalogRows, served,
    folderPath, folderIsGit, folderBasename, gitInitState, gitInitError,
    submitError, submitting, appEnvText, setAppEnvText, envParsed,
    stepIdx, setStepIdx, steps, currentStep, isLastStep, canAdvance,
    nextButtonRef, nameInputRef, isEditMode, isCloudFlow, conn, conns, draft,
    nameError, aiChoices, unfinished, isValid, claude, aiLanes, aiNotice, myModel, showMyModel,
    aiScope, setAiScope, holdsAi, replacesServer, connectedProviders,
    handlePickFolder, handleInitGit, handleSubmit, openExternal,
  }
}

type ProjectModalState = ReturnType<typeof useProjectModalState>

export type { ProjectModalState }
export { useProjectModalState }
