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
import { useGitHubConnect } from '../../../hooks/useGitHubConnect'
import { githubService } from '../../../services/githubService'
import { extractError } from '../../../utils/apiError'
import { GITHUB_REPO_REGEX, hasDesktopBridge } from './types'
import type { ExecutionMode, ProjectModalProps } from './types'
import { useConnTransport } from './transport'
import { useCreateClaudeAccess } from './claudeChoice'
import { editRepoField, githubStepStatus } from './githubStatus'
import { canLeaveProjectStep, canSubmit, createSteps } from './stepGate'
import { MY_MODEL, accessNotice, aiItems, chosenModel, connectedVendors, followed, laneKinds, missingLanes, modelOn, picksModel } from './aiLane'
import { AI_SCOPE_DEFAULT, draftHoldsAi } from './aiScope'
import type { AiScope } from './aiScope'
import { useDraftTarget } from './draft'
import { useTeamTarget } from '../../../components/ConnectProvider/teamTarget'
import { hasTeamBridge } from '../../../services/teamService'
import { useMyModel } from './myModel'
import { useReplacedServer, useWorkspaceServer } from './replacedServer'
import { missingProviders, myModelHarness, ownHarnessOn } from '../../DevToolsPage/Harness/harnessDefs'
import { oauthUnconfigured } from '../../DevToolsPage/IntegrationsTab/githubConnect'

function useProjectModalState({ isOpen, onClose, onSubmit, onCloud, initialValues }: ProjectModalProps) {
  const [name, setName] = useState('')
  const [githubRepo, setGithubRepo] = useState('')
  const [nameTouched, setNameTouched] = useState(false)
  const [repoBlurred, setRepoBlurred] = useState(false)
  const [githubToken, setGithubToken] = useState('')
  // The paste lane, open only when asked for. It lives here rather than in the step so a
  // half-typed token survives a Back/Next — the step body is rebuilt on every render.
  const [githubTokenLane, setGithubTokenLane] = useState(false)
  const [rulebookEnabled, setRulebookEnabled] = useState(true)
  // Chosen on the "How it runs" step in the desktop app; on the web there is no choice and
  // every project is a cloud one.
  const [executionMode, setExecutionMode] = useState<ExecutionMode>(hasDesktopBridge ? 'local' : 'cloud')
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
  // Desktop: the native folder picker supplies the repo; no GitHub fields. A Cloud pick
  // there never reaches these steps — it leaves for the hosted wizard (`chooseCloud`).
  // (Edit mode has its own single panel.)
  const isDesktopLocal = !isEditMode && hasDesktopBridge
  // Web app is cloud-only.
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
  // In the app, a local create: the team's own line beside the draft's, once its rows are known.
  const team = useTeamTarget(!isCloudFlow && hasTeamBridge() ? claude.workspace?.id ?? null : null)
  const teamLine = team?.ready && team.known ? team : null
  const draft = useDraftTarget({ isCloudFlow, conn, claude, myModel, disabled: submitting, workspaceServer, teamShown: !!teamLine })

  // The GitHub grant this modal is looking at. `enabled` is not an optimisation: this modal
  // stays MOUNTED across close and reopen, so an unconditional read would ask GitHub for a
  // repository listing on every projects-page load for every signed-in user. The
  // desktop-local flow takes its repo from the folder picker and never asks.
  //
  // EDIT MODE ASKS TOO, and by `projectId` — *"when edit .. we should allow to change repo"*.
  // The grant is resolved server-side from the project's OWN connection row, so a project
  // given none reads `unset` and keeps the free-text box, and a project spending one gets the
  // picker over the repositories that grant actually reaches.
  //
  // CREATE PASSES NO `projectId`, and that is the answer to D2's other half rather than an
  // omission: there is no project yet, so there is no grant to resolve — the wizard reads
  // "Not connected" until a connect completes IN THIS wizard session, however many accounts
  // the user has already connected elsewhere. `github.connectId` is what that connect leaves
  // behind, and it rides out through `handleSubmit` to the post-create link.
  const githubEnabled = isOpen && isCloudFlow && !initialValues?.hosted
  const github = useGitHubConnect({ enabled: githubEnabled, projectId: initialValues?.id })
  // `login` is served by `GET /github/repos/`, so the connected row names the account. `org`
  // is not passed because it does not exist: GitHub's `setup_action=request` redirect names
  // no account, so the pending sentence stays generic rather than guessing one.
  const githubStatus = githubStepStatus(github.grant, github.phase,
    { login: github.login, oauthOff: oauthUnconfigured(github.error) })
  // Edit mode's Repository control — the same two the wizard draws, never its third. See
  // `editRepoField`: a hidden field in a panel with no Connect row is a repository that cannot
  // be changed, which is the bug this is fixing.
  const editRepoControl = editRepoField(githubStatus)

  // Name validation
  const isNameEmpty = name.trim().length === 0
  // Touched means TYPED, not blurred: the autofocused input blurs with nothing typed (focus
  // leaving it, a click elsewhere), which painted "required" before the user did anything.
  const nameError = nameTouched && isNameEmpty

  // Repo validation
  const isRepoFilled = githubRepo.trim().length > 0
  const isRepoValid = !isRepoFilled || GITHUB_REPO_REGEX.test(githubRepo.trim())
  const repoError = repoBlurred && isRepoFilled && !isRepoValid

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
    isRepoValid,
    isRepoMissing: isCloudFlow && !isEditMode && !isRepoFilled,
    envInvalid: !!envParsed.error,
    harnessMissing: !isEditMode && !harnessId,
    serverUnready: showMyModel && !myModel.payload,
    modelMissing,
  }
  const isValid = canSubmit(gate)

  const steps = createSteps(Boolean(onCloud))
  const currentStep = steps[stepIdx]
  const isLastStep = stepIdx === steps.length - 1

  // Gate Next on the fields the current step actually DRAWS. On cloud that is the name
  // alone: Repository sits in the GitHub section of the Configure step, one step forward.
  const canAdvance = currentStep === 'Project' ? canLeaveProjectStep(gate) : true

  useEffect(() => {
    if (initialValues) {
      setName(initialValues.name)
      setGithubRepo(initialValues.github_repo)
    } else {
      setName('')
      setGithubRepo('')
    }
    // Reset blur states and credential fields when modal opens/closes
    setNameTouched(false)
    setRepoBlurred(false)
    setGithubToken('')
    setGithubTokenLane(false)
    setRulebookEnabled(true)
    setExecutionMode(hasDesktopBridge ? 'local' : 'cloud')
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
    // CHANGING AN EDITED PROJECT'S REPOSITORY GOES THROUGH `link-repo`, not through the
    // project PATCH — the same call the wizard spends after Create and Integrations spends
    // from "Change repositories…", and for the same reason: pointing a project at a repo is
    // three writes, not one. It re-reads the live grant (so a repo outside it is refused
    // server-side), writes the project its credential from that grant, and REPLACES the
    // connection's `public_config.repo` display mirror. `Project.github_repo` stays the
    // source of truth (R177 v2) and the PATCH below sends the name `link-repo` actually
    // stored, not the string this form happened to hold.
    //
    // A THIRD COPY OF THAT SEQUENCE IS WHAT WOULD ROT. The PATCH already sets
    // `Project.github_repo` and revalidates, and it does NOT touch the mirror — so a repo
    // changed through it alone leaves the connection row naming the previous repository,
    // which is what the workflow builder prefills from and what webhooks are matched on.
    //
    // Only when the picker is what the user chose from. A free-text edit under a grant that
    // cannot list anything keeps today's path exactly: `link-repo` would 409 it, and refusing
    // an edit because GitHub is not connected is the bug one state over.
    const relinkTo = isEditMode && editRepoControl === 'picker'
      && githubRepo.trim() && githubRepo.trim() !== initialValues!.github_repo
      ? githubRepo.trim()
      : ''
    // Reported by the LINK's own words, never as "failed to save": a refusal here is about the
    // repository, and the project's name change has not been attempted yet.
    let linkError = ''
    const repoToSave = relinkTo
      ? githubService.linkRepo(initialValues!.id, relinkTo)
        .then(r => r.repo)
        .catch((e) => {
          linkError = extractError(e, 'That repository couldn’t be linked to this project.')
          throw e
        })
      : Promise.resolve(githubRepo)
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
    Promise.all([repoToSave, aiToSave]).then(([repo, aiId]) => onSubmit(
      name,
      repo,
      githubToken.trim() || undefined,
      claude.payload.anthropicKey,
      // Cloud asks neither question (R426): a cloud project always gets both.
      isCloudFlow ? true : rulebookEnabled,
      executionMode,
      aiId,
      claude.payload.oauthToken,
      folderPath || undefined,
      Object.keys(envDict).length > 0 ? envDict : undefined,
      Object.keys(providerKeys).length > 0 ? providerKeys : undefined,
      github.connectId || undefined,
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

  // Cloud, picked on the mode step: the hosted side's own wizard takes over, in this window.
  const chooseCloud = () => {
    if (!onCloud) return
    setSubmitting(true); setSubmitError(null)
    onCloud()
      .then(sentence => { if (sentence) setSubmitError(sentence); else onClose() })
      .finally(() => setSubmitting(false))
  }

  const openExternal = (url: string) =>
    window.varic ? window.varic.openExternal(url) : window.open(url, '_blank')

  return {
    name, setName, githubRepo, setGithubRepo, setNameTouched, setRepoBlurred,
    githubToken, setGithubToken, githubTokenLane, setGithubTokenLane,
    github, githubStatus, editRepoControl, rulebookEnabled, setRulebookEnabled,
    executionMode, setExecutionMode, chooseCloud, harnessId, setHarnessId, setHarnessTouched,
    folderPath, folderIsGit, folderBasename, gitInitState, gitInitError,
    submitError, submitting, appEnvText, setAppEnvText, envParsed,
    stepIdx, setStepIdx, steps, currentStep, isLastStep, canAdvance,
    nextButtonRef, nameInputRef, isEditMode, isCloudFlow, conn, conns, draft, teamLine,
    nameError, repoError, harnessItems, unfinished, isValid, claude, aiLanes, aiNotice, myModel, showMyModel,
    aiScope, setAiScope, holdsAi, replacesServer, aiModel: pickedModel, setAiModel, aiModelFor,
    handlePickFolder, handleInitGit, handleSubmit, openExternal,
  }
}

type ProjectModalState = ReturnType<typeof useProjectModalState>

export type { ProjectModalState }
export { useProjectModalState }
