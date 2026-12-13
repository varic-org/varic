import { onBox } from '../../../services/agentsLocalService'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import {
  Box, Button, Flex, Grid, Input, OptionSelect, Switch, Text, Textarea,
} from '@varic/ui'
import { Check } from '@varic/ui/icons'
import { devtoolsService } from '../../../services/devtoolsService'
import type { Project } from '../../../services/devtoolsService'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import type { BoxRow } from '../../../services/devtoolsService/boxesApi'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type {
  AgentBrowserStatus, AgentInput, AgentProvider, AgentsHealth, LocalAgent,
} from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { TOOL_GROUPS, riskText, toggleTools, toolHint, unsandboxed } from './agentOptions'
import { RulesCard } from './RulesCard'
import { AgentRepos } from './AgentRepos'
import { agentScope, placeable, providersHref, scopeKey } from './agentScope'
import { useAgentModelPicker } from './agentModels'
import { ModelPicker } from '../../../components/ModelPicker'
import { useConnectProvider } from '../../../components/ConnectProvider'
import { SIGN_IN_CLOUD_NOTE, providerDef, providerLabel } from '../../../providers/registry'
import { RunsBadge, RunsDetail } from './runsWhere'
import { AgentSources } from './AgentSources'
import { EVERY, sourcesHref } from './sourceAccess'

const ENGINE: Record<AgentProvider['harness'], string> = {
  claude: 'Runs on the claude CLI', codex: 'Runs on the codex CLI', pi: 'Runs on Pi',
}
export const UNTESTED = 'Pick a model that passed Test server. None has yet? Test your server, then pick it.'
const FOLDER = 'folder'
const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const

function Card({ title, children }: { title?: string; children: ReactNode }) {
  return <Box bg="bg.canvas" borderWidth="1px" borderColor="border.default" borderRadius="14px" overflow="hidden">
    {title && <Text px="16px" pt="12px" pb="4px" {...LABEL}>{title}</Text>}
    {children}
  </Box>
}

/** `stack`: a wide control (a picker) sits under the words, full width, instead of beside them. */
function Row({ label, desc, first, stack, children }: { label: string; desc?: ReactNode; first?: boolean; stack?: boolean; children?: ReactNode }) {
  return <Flex direction={stack ? 'column' : 'row'} align={stack ? 'stretch' : 'center'} gap={stack ? '8px' : '12px'} minH="52px" px="16px" py="10px"
    borderTopWidth={first ? 0 : '1px'} borderColor="border.subtle">
    <Box flex={stack ? undefined : '1'} minW="0">
      <Text fontSize="14px" fontWeight={500}>{label}</Text>
      {desc && <Box fontSize="12.5px" color="fg.muted">{desc}</Box>}
    </Box>
    {children}
  </Flex>
}

interface AgentFormProps {
  agent?: LocalAgent
  /** The project a new agent starts on; 0 = none. */
  projectId: number
  /** The workspace it is made in (null/undefined: the active one). */
  workspaceId?: number | null
  /** Its name, for where it runs. */
  workspace?: string
  onSave: (input: AgentInput) => Promise<void>
  onClose: () => void
}

export function AgentForm({ agent, projectId, workspaceId, workspace = '', onSave, onClose }: AgentFormProps) {
  const navigate = useNavigate()
  const [draft, setDraft] = useState<AgentInput>(agent
    ? { name: agent.name, instructions: agent.instructions, model: agent.model, provider: agent.provider,
      project_id: agent.project_id, box_id: agent.box_id ?? null, tools: [...agent.tools], workdir: agent.workdir, effort: agent.effort,
      network: agent.network, sandbox: agent.sandbox, worktree: agent.worktree, rules: agent.rules, proactive: agent.proactive, proactive_tz: agent.proactive_tz, approvals: agent.approvals,
      repos: agent.repos ?? [], sources: agent.sources }
    : { name: '', instructions: '', model: '', provider: '', project_id: projectId || null, workspace_id: workspaceId ?? null, box_id: null,
      tools: ['read', 'ls', 'find', 'grep'], workdir: '', effort: '', network: true, rules: [], proactive: '', proactive_tz: '', repos: [], sources: EVERY })
  const [projects, setProjects] = useState<Project[]>([])
  const folder = projects.find(p => p.id === draft.project_id)?.folder || draft.workdir
  const wsId = agent?.workspace_id ?? workspaceId ?? null
  const [boxes, setBoxes] = useState<BoxRow[]>([])
  const scope = agentScope({ ...draft, workspace_id: wsId })
  const where = scopeKey(scope)
  const [providers, setProviders] = useState<AgentProvider[] | null>(null)
  const [health, setHealth] = useState<AgentsHealth | null | undefined>()
  const [browser, setBrowser] = useState<AgentBrowserStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (patch: Partial<AgentInput>) => setDraft(d => ({ ...d, ...patch }))
  // Bumped by Refresh and by a connect: the logins and their models are read again.
  const [reload, setReload] = useState(0)
  const connect = useConnectProvider({ projectId: draft.project_id, workspaceId: wsId, onProviders: () => setReload(n => n + 1) })
  const picker = useAgentModelPicker({ scope, projectId: draft.project_id ?? null, workspaceId: wsId, disabled: busy || !providers,
    reload, connect, value: { provider: draft.provider, model: draft.model, effort: draft.effort ?? '' }, onChange: p => set(p) })

  useEffect(() => {
    devtoolsService.listProjects()
      .then(ps => setProjects(placeable(ps, wsId, onBox(), projectId)))
      .catch(e => setError(extractError(e, 'Could not load projects.')))
    service.health().then(setHealth).catch(() => setHealth(null))
  }, [projectId, wsId])
  useEffect(() => {
    if (wsId !== null) boxesApi.listBoxes(wsId).then(setBoxes).catch(() => setBoxes([]))
  }, [wsId])
  useEffect(() => {
    setProviders(null)
    service.providers(scope)
      .then(ps => {
        setProviders(ps)
        // No vendor is preselected: the only login is the answer, otherwise the person picks.
        setDraft(d => ({ ...d, provider: ps.some(p => p.id === d.provider) ? d.provider : ps.length === 1 ? ps[0].id : '' }))
      })
      .catch(e => { setProviders([]); setError(extractError(e, 'Could not read the AI logins it can use.')) })
  }, [where, reload])
  const save = async () => {
    setBusy(true)
    setError('')
    try { await onSave({ ...draft, name: draft.name.trim(), instructions: draft.instructions.trim() }) }
    catch (e) { setError(extractError(e, 'Could not save the agent.')) }
    finally { setBusy(false) }
  }
  const provider = providers?.find(p => p.id === draft.provider)
  // On the user's own server only a model that passed Test server runs (D2); none yet is said here.
  const untested = draft.provider === 'endpoint' && !draft.model
  // A gateway lists no model, so none is picked for the agent: with none, every turn is refused.
  const needsModel = !!providerDef(draft.provider)?.live_models && !draft.model
  const cloud = onBox()
  const noProject = draft.project_id === null
  const boxed = draft.sandbox ?? true
  const browserEnabled = draft.tools.includes('browser')
  const savedBrowser = agent?.sandbox && agent.tools.includes('browser')
  useEffect(() => {
    if (!agent?.id || !savedBrowser) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    const refresh = () => service.browserStatus(agent.id).then(status => {
      if (!active) return
      setBrowser(status)
      if (status.state === 'installing') timer = setTimeout(refresh, 2500)
    }).catch(() => {
      if (active) timer = setTimeout(refresh, 5000)
    })
    void refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [agent?.id, savedBrowser])
  const pickable = !cloud && typeof window !== 'undefined' && !!window.varic?.pickFolder
  const workOn = (project_id: number | null, workdir: string) => set({ project_id, workdir,
    ...(project_id !== draft.project_id && { box_id: null, provider: '', model: '', sources: EVERY }), ...(project_id === null && { worktree: false }) })
  const pickFolder = () => void window.varic?.pickFolder().then(r => {
    const dir = (r as { dir?: string } | null)?.dir
    if (dir) workOn(null, dir)
  })
  const ready = cloud || (health === undefined ? null : !!(health?.sandbox?.image && health.sandbox.ready))
  const installed = cloud || (provider ? health?.harnesses?.[provider.harness]?.installed : undefined)

  return <Flex direction="column" minH="100%" bg="bg.canvas">
    <Flex align="center" gap="14px" px="32px" py="14px" bg="bg.subtle" borderBottomWidth="1px" borderColor="border.default">
      <Box minW="0">
        <Flex align="center" gap="10px" wrap="wrap"><Text as="h1" fontSize="18px" fontWeight={600}>{agent ? `Edit ${agent.name}` : 'New agent'}</Text>
          <RunsBadge runs={cloud ? 'cloud' : 'computer'} /></Flex>
        <RunsDetail runs={cloud ? 'cloud' : 'computer'} workspace={workspace} workspaceId={noProject ? wsId : null} />
      </Box>
      <Flex ml="auto" gap="6px">
        <Button variant="ghost" disabled={busy} onClick={onClose}>Cancel</Button>
        <Button disabled={busy || !draft.name.trim() || !draft.provider || untested || needsModel} onClick={() => void save()}>
          {busy ? 'Saving…' : agent ? 'Save changes' : 'Create agent'}</Button>
      </Flex>
    </Flex>

      <Grid templateColumns={{ base: '1fr', lg: 'repeat(2, minmax(0, 1fr))' }} gap="20px" p="20px 32px 32px" alignItems="start">
        <Flex direction="column" gap="20px">
          <Card>
            <Box px="18px" pt="14px" pb="10px">
              <Input border="0" bg="transparent" px="0" h="36px" fontSize="22px" fontWeight={600} aria-label="Name"
                placeholder="Name it" value={draft.name} disabled={busy} onChange={e => set({ name: e.target.value })} />
            </Box>
            <Box px="18px" pt="12px" pb="14px" borderTopWidth="1px" borderColor="border.subtle">
              <Textarea border="0" bg="transparent" px="0" h="150px" resize="none" fontSize="14.5px" lineHeight="1.6"
                aria-label="Instructions" value={draft.instructions} disabled={busy}
                placeholder="Each morning, read the commits since yesterday and write a short summary grouped by area."
                onChange={e => set({ instructions: e.target.value })} />
              <Text fontSize="12px" color="fg.muted" mt="6px">The goal, the limits, how to report back.</Text>
            </Box>
          </Card>
          <Card title="Where it works">
            <Row first label="Works on" desc={<>
                {noProject && !draft.workdir ? 'A folder of its own on the worker it runs on' : noProject ? 'This folder, when it runs on this computer' : 'The project’s repo, on the project’s worker'}
                {!cloud && folder && <Text fontFamily="mono" fontSize="12px" wordBreak="break-all">{folder}</Text>}
                {!cloud && <Flex gap="10px">
                  {noProject && draft.workdir && <Button variant="link" size="sm" fontSize="12.5px" disabled={busy} onClick={pickFolder}>Change folder</Button>}
                  {folder && window.varic?.openFolder && <Button variant="link" size="sm" fontSize="12.5px" onClick={() => void window.varic?.openFolder?.(folder)}>Open folder</Button>}
                </Flex>}
              </>}>
              <Box w="200px" flexShrink={0} title={agent && !noProject ? 'An agent keeps the project it was made with' : undefined}>
                <OptionSelect size="sm" aria-label="Project" value={draft.project_id ? String(draft.project_id) : draft.workdir ? FOLDER : ''}
                  disabled={busy || (!!agent && !noProject)}
                  items={[{ value: '', label: 'Its own folder' },
                    ...(pickable ? [{ value: FOLDER, label: draft.workdir ? draft.workdir.split(/[\\/]/).filter(Boolean).pop() ?? draft.workdir : 'A folder on this computer…' }] : []),
                    ...projects.filter(p => !agent || p.id === draft.project_id).map(p => ({ value: String(p.id), label: p.name }))]}
                  onValueChange={v => v === FOLDER ? pickFolder() : workOn(v ? Number(v) : null, '')} />
              </Box>
            </Row>
            {noProject && <Row label="Runs on" desc="The worker its turns run on">
              <Box w="200px" flexShrink={0}>
                <OptionSelect size="sm" aria-label="Runs on" value={String(draft.box_id ?? '')} disabled={busy}
                  items={[{ value: '', label: `Workspace default (${boxes.find(b => b.is_default)?.name ?? (cloud ? 'none yet' : 'this computer')})` },
                    ...boxes.map(b => ({ value: String(b.id), label: b.online ? b.name : `${b.name} · offline` }))]}
                  onValueChange={v => set({ box_id: v ? Number(v) : null, provider: '', model: '' })} />
              </Box>
            </Row>}
            <Row stack label="GitHub repos" desc={noProject ? 'The repos it works on through GitHub' : 'Its project’s repo, unless you pick others'}>
              <AgentRepos scope={scope} value={draft.repos ?? []} disabled={busy} onChange={repos => set({ repos })} />
            </Row>
          </Card>
          <Card title="Sources">
            <Row first label="What it can ask" desc={<>{noProject ? 'The workspace’s' : 'This project’s'} connected sources ·{' '}
              <Button variant="link" size="sm" fontSize="12.5px" color="accent.solid" fontWeight={600}
                onClick={() => navigate(sourcesHref())}>Manage sources ›</Button></>} />
            <AgentSources scope={scope} value={draft.sources} disabled={busy}
              onChange={sources => set({ sources })} />
          </Card>
          {error && <Text role="alert" color="danger.solid">{error}</Text>}
        </Flex>

        <Flex direction="column" gap="20px">
          <Card title="Model">
            <Row first label="AI accounts" desc={<>The agent uses {noProject ? 'the workspace’s' : 'this project’s'} AI accounts ·{' '}
              <Button variant="link" size="sm" fontSize="12.5px" color="accent.solid" fontWeight={600}
                onClick={() => navigate(providersHref(scope))}>Manage AI providers ›</Button></>} />
            {providers && !providers.length
              ? <Row label="Model" desc={`This ${noProject ? 'workspace' : 'project'} has no AI account yet.`}>
                <Button size="sm" onClick={() => void connect.connectAny()}>Connect an AI provider</Button>
              </Row>
              : <Row label="Model" desc={<Flex align="center" gap="5px" wrap="wrap">
                  {provider && <Flex align="center" gap="5px" color={installed ? 'success.solid' : 'warning.solid'}>
                    {installed && <Check size={13} aria-hidden />}{provider.label} · {ENGINE[provider.harness]} · {cloud ? `on ${noProject ? 'its' : 'the project’s'} worker` : installed ? 'installed' : 'not installed'}
                  </Flex>}
                  <Button variant="link" size="sm" fontSize="12.5px" disabled={!providers} onClick={() => setReload(n => n + 1)}>Refresh</Button>
                </Flex>}>
                <ModelPicker {...picker} />
              </Row>}
            {untested && <Row label="Your server" desc={UNTESTED}>
              <Button size="sm" onClick={() => void connect.test().then(() => setReload(n => n + 1))}>Test your server</Button>
            </Row>}
            {needsModel && <Text px="16px" pb="10px" fontSize="12.5px" color="fg.muted" role="note">Choose the {providerLabel(draft.provider)} model this agent runs on.</Text>}
            {cloud && <Text px="16px" pb="10px" fontSize="12.5px" color="fg.muted" role="note">{SIGN_IN_CLOUD_NOTE}</Text>}
          </Card>
          {connect.dialog}

          <Card title="Permissions">
            {TOOL_GROUPS.map((p, i) => <Row key={p.label} first={i === 0} label={p.label} desc={toolHint(p, cloud, boxed ? ready : false)}>
              <Box flexShrink={0}><Switch aria-label={p.label} disabled={busy} checked={p.tools.every(t => draft.tools.includes(t))}
                onChange={on => set({ tools: toggleTools(draft.tools, p.tools, on) })} /></Box>
            </Row>)}
            <Row label="Browser" desc={!boxed ? 'Requires a sandbox.' : browserEnabled && browser
              ? <Text role="status">{browser.state === 'failed' ? 'Installation failed. ' : ''}{browser.message}</Text>
              : 'Saving with Browser on installs Playwright and Chromium on the worker.'}>
              <Box flexShrink={0}><Switch aria-label="Browser" checked={boxed && browserEnabled} disabled={busy || !boxed}
                onChange={on => set({ tools: toggleTools(draft.tools, ['browser'], on) })} /></Box>
            </Row>
            <Row label="Internet access" desc={boxed ? 'Install packages, read docs and call web APIs from its sandbox'
              : `Applies in the sandbox only — without it, it has ${cloud ? 'the worker’s' : 'this computer’s'} network`}>
              <Box flexShrink={0}><Switch aria-label="Internet access" disabled={busy} checked={draft.network ?? true} onChange={network => set({ network })} /></Box>
            </Row>
            <Row label="Run in a sandbox" desc={boxed ? 'A Linux container that sees only the working folder'
              : `Runs ${cloud ? `straight on ${noProject ? 'its' : 'the project’s'} worker, as its own user,` : 'on this computer'} with its own tools. Touching a file outside the working folder asks first; only the sandbox fully walls it in.`}>
              <Box flexShrink={0}><Switch aria-label="Run in a sandbox" disabled={busy} checked={boxed} onChange={sandbox => set({ sandbox, tools: sandbox ? draft.tools : toggleTools(draft.tools, ['browser'], false) })} /></Box>
            </Row>
            {!noProject && <Row label="Own worktree per chat" desc="Each new chat works on its own branch in a copy of the repo, so chats in parallel never clash. Removed after a run that changed nothing.">
              <Box flexShrink={0}><Switch aria-label="Own worktree per chat" disabled={busy} checked={draft.worktree ?? false} onChange={worktree => set({ worktree })} /></Box>
            </Row>}
            {boxed && (cloud ? <Text px="16px" pb="10px" fontSize="12.5px" color="fg.muted">Runs in a sandbox on {noProject ? 'its' : 'the project’s'} worker, or the turn stops if it can’t start; with Internet access on it can reach the web, never the worker or its network.</Text>
              : health?.sandbox && <Text px="16px" pb="10px" fontSize="12.5px" color="fg.muted">
              {ready ? `Runs in a ${health.sandbox.runtime === 'podman' ? 'Podman' : 'Docker'} sandbox, or the turn stops if it can’t start; with Internet access on it can reach the web, never this computer or your network.`
                : health.sandbox.ready ? 'The sandbox isn’t set up yet — set it up from the Agents page.' : health.sandbox.message}</Text>)}
            {unsandboxed(draft, ready) && <Box m="0 12px 12px" p="9px 12px" borderRadius="9px" bg="warning.subtle"
              color="warning.solid" fontSize="13px" role="note">Not sandboxed yet. {riskText(draft.tools)}</Box>}
          </Card>
          <RulesCard rules={draft.rules ?? []} proactive={draft.proactive ?? ''} tz={draft.proactive_tz ?? ''} approvals={draft.approvals ?? 'ask'} disabled={busy} onChange={set} />
        </Flex>
      </Grid>
  </Flex>
}
