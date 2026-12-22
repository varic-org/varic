// Everything the create/edit modal knows: state, derived values, effects and handlers.
// The whole hook run of the original component moved here as ONE contiguous block, in
// order, so the sequence React sees is unchanged. `.tsx` because harnessItems builds a
// Badge element for the "Not connected" end label.
import { useState, useEffect, useMemo, useRef } from 'react'
import { Badge } from '@varic/ui'
import { parseEnv, toSaveEnv } from '../../../utils/appEnv'
import { devtoolsService } from '../../../services/devtoolsService'
import type { Harness, HarnessModel } from '../../../services/devtoolsService'
import { payloadCredential, rowDelivers } from '../../../components/ProviderConnections'
import type { ConnRow } from '../../../types/providers'
import { providerLabel } from '../../../providers/registry'
import { useProviderConnections } from '../../../hooks/useProviderConnections'
import { extractError } from '../../../utils/apiError'
import { hasDesktopBridge } from './types'
import type { ProjectModalProps } from './types'
import { useConnTransport } from './transport'
import { useCreateClaudeAccess } from './claudeChoice'
import { useRepoPick } from './RepositoryStep'
import { canLeaveProjectStep, canLeaveRepoStep, canSubmit, createSteps } from './stepGate'
import { MY_MODEL, accessNotice, aiItems, chosenModel, connectedVendors, followed, laneKinds, missingLanes, modelOn, picksModel } from './aiLane'
import { AI_SCOPE_DEFAULT, draftHoldsAi } from './aiScope'
import type { AiScope } from './aiScope'
import { useDraftTarget } from './draft'
import { useMyModel } from './myModel'
import { useReplacedServer, useWorkspaceServer } from './replacedServer'
import { missingProviders, myModelHarness, ownHarnessOn } from '../../DevToolsPage/Harness/harnessDefs'

function useProjectModalState({ isOpen, onSubmit, initialValues }: ProjectModalProps) {
  const [name, setName] = useState('')
  const [nameTouched, setNameTouched] = useState(false)
  const [rulebookEnabled, setRulebookEnabled] = useState(true)
  // The harness IS the vendor choice, named for who does the work. `touched`
  // exists because the picker auto-follows the first provider you connect — but
  // must stop the moment you make the choice yourself, or connecting a second
  // vendor would silently overwrite your intent. That silent overwrite is the
  // bug this whole screen replaces.
  const [harnessId, setHarnessId] = useState('')
  const [harnessTouched, setHarnessTouched] = useState(false)
  // The model picked for a gateway chosen as the AI (`aiLane.picksModel`); '' until one is.
  const [aiModel, setAiModel] = useState('')
  // Whose the AI connected here is (`aiScope.ts`): the workspace's unless the user says this
  // project only. Asked once the draft holds one.
  const [aiScope, setAiScope] = useState<AiScope>(AI_SCOPE_DEFAULT)
  const [builtins, setBuiltins] = useState<Harness[]>([])
  const [catalog, setCatalog] = useState<HarnessModel[]>([])
  const [harnessesFailed, setHarnessesFailed] = useState(false)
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
  // The built-ins, fetched WITHOUT a project id — there is no project yet. The
  // alternative is a hardcoded copy of the harness list in this file, which is
  // the second-source-of-truth that goes stale the day a model changes.
  // Asked on every open of the create wizard: Create is held until an AI is chosen, so a
  // list that failed once must be askable again, and reopening is how.
  useEffect(() => {
    if (!isOpen || isEditMode) return
    let alive = true
    setHarnessesFailed(false)
    devtoolsService.listHarnesses(null)
      .then((d) => {
        if (!alive) return
        setBuiltins(d.harnesses.filter((x) => x.listed !== false && x.is_builtin))
        setCatalog(d.models ?? [])
      })
      .catch(() => { if (alive) setHarnessesFailed(true) })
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
  const showMyModel = harnessId === MY_MODEL || myModel.url.trim() !== ''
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
  // harness picker's connected vendors, and when it disagreed with what the payload
  // actually carried, the screen said connected about a key that was never sent.
  const willDeliver = (r: ConnRow) => rowDelivers(r, true)
  // Which vendors this form will actually deliver a credential for. A harness
  // whose vendor is not connected can still be CHOSEN — the row just says so —
  // because forbidding it would hide the option that explains what to connect.
  const connectedProviders = useMemo(() => {
    return connectedVendors(conns.filter(willDeliver).map(r => r.kind), claude.delivers, claude.heldProviders)
  }, [conns, willDeliver, claude.delivers, claude.heldProviders])

  // A vendor's crew, in its own words, read from the catalog rather than a second
  // copy of the tier table here.
  const crewOf = (provider: string) => {
    const of = (tier: string) => catalog.find((m) => m.provider === provider && m.tier === tier)
    // 2026-08-10 retier: the builtins write on mid and review on best
    // (BUILTIN_TIERS / migration 0086) — the fallbacks cover a two-model vendor.
    const writer = of('mid') ?? of('best')
    const reviewer = of('best') ?? of('mid')
    if (!writer || !reviewer) return null
    return `${writer.name} writes · ${reviewer.name} reviews`
  }

  // The list (`aiLane.aiItems`): the vendors' AIs and the gateways, connected first; "My model"
  // -- a fourth place to run, not a crew -- where the approved mock put it; the mixed crews.
  const harnessItems = useMemo(() => aiItems(builtins, connectedProviders, crewOf).map(({ connected, ...item }) => ({
    ...item, endLabel: connected ? undefined : <Badge tone="warning">Not connected</Badge>,
  })), [builtins, connectedProviders, catalog])

  // FOLLOW the first provider connected — until the human picks for themselves.
  // After that their choice is final: connecting a second vendor must never
  // silently re-point the project, which is exactly what used to happen.
  useEffect(() => {
    if (harnessTouched || isEditMode) return
    const match = followed(builtins, connectedProviders)
    if (match && match !== harnessId) setHarnessId(match)
  }, [builtins, connectedProviders, harnessTouched, harnessId, isEditMode])

  // The chosen AI's credential lanes (`aiLane.ts`), the only access Configure draws: its
  // one vendor, or for a mixed crew every vendor its models run on.
  const harness = builtins.find((b) => b.id === harnessId)
  const aiLanes = laneKinds(!harness ? (picksModel(harnessId) ? [harnessId] : [])
    : harness.provider ? [harness.provider] : missingProviders(catalog, harness, []))
  // A gateway chosen: its model, asked for in the one model picker once the gateway is connected.
  const pickedModel = modelOn(harnessId, aiModel)
  const modelMissing = picksModel(harnessId) && !pickedModel
  const aiModelFor = picksModel(harnessId) && connectedProviders.has(harnessId) ? harnessId : ''
  // Rows the user started but never finished, for a provider the chosen AI does not need. These
  // WARN, they don't block: silently dropping a key someone began to add is worse.
  const unfinished = conns.filter(r => !aiLanes.includes(r.kind) && r.status !== 'staged' && !willDeliver(r))
  // About the choice itself: none made (Create is held), or the chosen AI has no credential
  // yet. A ChatGPT project is not warned about a Claude it does not use.
  const aiNotice = isEditMode ? null : accessNotice({
    harnessId, harnessesFailed, missing: missingLanes(aiLanes, connectedProviders).map(providerLabel),
    needsModel: modelMissing ? providerLabel(harnessId) : undefined,
  })
  // Something to place: a credential this draft holds of its own, or its tested server.
  // A workspace-wide My model replaces the workspace's server: said, never silent.
  const replacesServer = useReplacedServer(claude.workspace?.id, myModel.payload?.base_url ?? '', !!myModel.payload)
  const holdsAi = draftHoldsAi({ keys: conns.some(willDeliver), claudeOwn: claude.own, server: !!myModel.payload, model: !!pickedModel })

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
    harnessMissing: !isEditMode && !harnessId,
    serverUnready: showMyModel && !myModel.payload,
    modelMissing,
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
    setHarnessId('')
    setHarnessTouched(false)
    setAiModel('')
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
    // Reported in its own words: a refusal here is about the AI, not the project.
    let linkError = ''
    // A choice that is a provider, not a harness ("My model", a gateway): its harness is built
    // here on the model -- the writer and every other role start on it, each editable later in
    // Settings. My model's is the one the run actually TESTED: with the field left empty, Test
    // server picks the server's first chat model, and that is the one that passed.
    const served = harnessId === MY_MODEL && myModel.payload
      ? (myModel.payload.model || myModel.checks.run?.tested_model || '').trim() : ''
    const ownModel = harnessId === MY_MODEL || picksModel(harnessId)
    const model = isEditMode ? null : chosenModel(harnessId, served, aiModel)
    // Listed fresh, not from the list fetched on open: a create that failed after this made
    // the harness must reuse it on retry, never add another to the account's library.
    const aiToSave: Promise<string | undefined> = model
      ? devtoolsService.listHarnesses(null)
        .then(d => ownHarnessOn(d.harnesses, model.id)?.id
          ?? devtoolsService.createHarness(null, myModelHarness(model.id, model.label)).then(h => h.id))
        .catch((e) => {
          linkError = extractError(e, 'Your model couldn’t be set as this project’s AI.')
          throw e
        })
      : ownModel && !isEditMode
        ? Promise.reject(new Error('no model')).catch((e) => {
          linkError = harnessId === MY_MODEL ? 'Pick the model to use, test it, then create the project.'
            : 'Pick the model to use, then create the project.'
          throw e
        })
        : Promise.resolve(harnessId && !ownModel ? harnessId : undefined)
    // How to pay for Claude is sent only where Claude is in play: the AI runs on it, or a Claude
    // credential was added in the list (beside My model, say). Otherwise nothing about Claude.
    const claudeDrawn = aiLanes.includes('anthropic') || !!(claude.payload.anthropicKey || claude.payload.oauthToken)
    aiToSave.then(aiId => onSubmit(
      name,
      isCloudFlow ? repo.pick : '',
      claude.payload.anthropicKey,
      // Cloud asks neither question (R426): a cloud project always gets both.
      isCloudFlow ? true : rulebookEnabled,
      aiId,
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
      .catch(() => setSubmitError(linkError || 'Failed to create project.'))
      .finally(() => setSubmitting(false))
  }

  const openExternal = (url: string) =>
    window.varic ? window.varic.openExternal(url) : window.open(url, '_blank')

  return {
    name, setName, setNameTouched, repo, rulebookEnabled, setRulebookEnabled,
    harnessId, setHarnessId, setHarnessTouched,
    folderPath, folderIsGit, folderBasename, gitInitState, gitInitError,
    submitError, submitting, appEnvText, setAppEnvText, envParsed,
    stepIdx, setStepIdx, steps, currentStep, isLastStep, canAdvance,
    nextButtonRef, nameInputRef, isEditMode, isCloudFlow, conn, conns, draft,
    nameError, harnessItems, unfinished, isValid, claude, aiLanes, aiNotice, myModel, showMyModel,
    aiScope, setAiScope, holdsAi, replacesServer, aiModel: pickedModel, setAiModel, aiModelFor,
    handlePickFolder, handleInitGit, handleSubmit, openExternal,
  }
}

type ProjectModalState = ReturnType<typeof useProjectModalState>

export type { ProjectModalState }
export { useProjectModalState }
