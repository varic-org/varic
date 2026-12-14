import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, Text } from '@varic/ui'
import { ChevronLeft } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentScope, AgentsHealth, KeptWork, LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { AgentList } from './AgentList'
import { blankAgent } from './AgentForm'
import { untitledName } from './homeRows'
import { AgentDetail } from './AgentDetail'
import { TriggerConnections } from './TriggerConnections'
import { agentsTriggerService, type SlackScope } from '../../../services/agentsTriggerService'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { latestFailures } from './triggerPresentation'
import { TriggersView } from './TriggersView'
import { TemplateGallery } from './TemplateGallery'
import { Home } from './Home'
import { useActiveWorkspace } from '../../../hooks/useActiveWorkspaceId'
import { hasCloudAccount, useCloudAccount } from '../../../auth/useCloudAccount'
import { hostWhere, useTeamRows } from '../../../hooks/useTeamRows'
import { groupsFor, hostedAsk, MINE_PATH, newTeamAgentPath, teamAgentPath } from '../../../utils/teamRows'
import type { TeamAgent } from './AgentList'
import { openTeam } from '../WorkspaceSettings/teamOpen'
import { RunsChoice } from './runsWhere'
import { PageSkeleton } from '../PageSkeleton'
import { RUN_NOW } from './runRows'
import type { Runs } from './runsWhere'

// `projectId` 0: every agent of the workspace the person is in.
interface AgentsLocalTabProps { projectId: number }

/** What the center shows: Home (no agent open), an agent's page, or a step of making one. */
type Page = 'home' | 'agent' | 'ask' | 'gallery' | 'triggers' | 'connections'

export default function AgentsLocalTab({ projectId }: AgentsLocalTabProps) {
  const workspace = useActiveWorkspace()
  const workspaceId = workspace === undefined ? undefined : workspace?.id ?? null
  // In the app the team is the HOSTED workspace: its name, never this computer's record of it.
  const account = useCloudAccount()
  const wsName = (hasCloudAccount() ? account?.workspace : workspace?.name) ?? ''
  const groups = useMemo(() => groupsFor(hostWhere()), [])
  // The app's own page runs its agents here; a hosted page's run on the workspace's boxes.
  const runs: Runs = groups.mine ? 'computer' : 'cloud'
  const team = useTeamRows<TeamAgent>('agents', groups.teamFromShell && !projectId)
  const [search] = useSearchParams()
  const ask = useMemo(() => hostedAsk(`?${search.toString()}`), [search])
  const [teamError, setTeamError] = useState('')
  const slackScope = useMemo((): SlackScope | null => (projectId ? { project_id: projectId } : workspaceId != null ? { workspace_id: workspaceId } : workspaceId === null ? {} : null),
    [projectId, workspaceId])
  const here = useMemo<AgentScope>(() => (projectId ? { project_id: projectId } : { workspace_id: workspaceId ?? null, box_id: null }),
    [projectId, workspaceId])
  const [page, setPage] = useState<Page>(ask.newTeam ? 'gallery' : ask.agent ? 'agent' : 'home')
  const [template, setTemplate] = useState<string | null>(ask.template)
  const [triggerAgent, setTriggerAgent] = useState<LocalAgent | null>(null)
  const [triggerRows, setTriggerRows] = useState<AgentTrigger[] | null>(null)
  const [failedTriggers, setFailedTriggers] = useState(new Set<number>())
  const refreshTriggers = useCallback(async () => {
    try { const [rows, fires] = await Promise.all([agentsTriggerService.list(), agentsTriggerService.fires()]); setTriggerRows(rows); setFailedTriggers(latestFailures(fires)) }
    catch { }
  }, [])
  useEffect(() => { void refreshTriggers(); const timer = window.setInterval(() => void refreshTriggers(), 5000); return () => window.clearInterval(timer) }, [refreshTriggers])
  const [triggerId, setTriggerId] = useState<number | 'new' | null>(null)
  const [focusTurn, setFocusTurn] = useState<number>()
  const [agents, setAgents] = useState<LocalAgent[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(ask.agent)
  // The agent just made by Start blank or Use, open on its setup.
  const [setupId, setSetupId] = useState<number | null>(null)
  const [health, setHealth] = useState<AgentsHealth | null>(null)
  const [healthError, setHealthError] = useState('')
  const [error, setError] = useState('')
  const [kept, setKept] = useState<KeptWork[]>([])
  const [loading, setLoading] = useState(true)
  // Bumped when this page adds or takes back an agent: a list read before that is dropped.
  const loads = useRef(0)
  const load = useCallback(async () => {
    const mine = ++loads.current
    try {
      const rows = await service.listAgents()
      if (mine !== loads.current) return
      setAgents(rows.filter(a => projectId ? a.project_id === projectId : workspaceId == null || a.workspace_id === workspaceId))
      setError('')
    } catch (e) { setError(extractError(e, 'Could not load agents.')) }
    finally { setLoading(false) }
  }, [projectId, workspaceId])
  const loadHealth = useCallback(async () => {
    try { setHealth(await service.health()); setHealthError('') }
    catch (e) { setHealthError(extractError(e, 'Could not reach the local orchestrator.')) }
  }, [])
  useEffect(() => { void load(); void loadHealth(); const timer = window.setInterval(() => void load(), 5000); return () => window.clearInterval(timer) }, [load, loadHealth])
  const selected = agents.find(a => a.id === selectedId)
  // New agent and a ready-made agent's Use ask the same question first: in the cloud, or here.
  const askFirst = groups.ask && !projectId
  const mine = new Set(agents.map(a => a.id))
  const projectTriggers = (triggerRows ?? []).filter(t => mine.has(t.agent_id))
  const triggerCount = projectTriggers.filter(t => t.enabled).length
  const triggerFailed = projectTriggers.some(t => failedTriggers.has(t.id))
  // Another agent or Home leaves a setup by the effect below; its own run means it ran, so it stays.
  const open = (id: number, turn?: number) => {
    if (id === setupId && turn !== undefined) setSetupId(null)
    setSelectedId(id); setFocusTurn(turn); setPage('agent')
  }
  const home = () => { setSelectedId(null); setPage('home') }
  const back = () => setPage(selected ? 'agent' : 'home')
  // Made at once, where it was asked for, and opened on its setup with the inspector beside it.
  const setUp = (agent: LocalAgent) => {
    loads.current++
    setAgents(rows => [agent, ...rows.filter(a => a.id !== agent.id)]); open(agent.id); setSetupId(agent.id)
  }
  const blank = async () => {
    setTeamError('')
    try {
      // Names are unique in the workspace (R565), not only on this page.
      const taken = (await service.listAgents()).filter(a => workspaceId == null || a.workspace_id === workspaceId).map(a => a.name)
      setUp(await service.createAgent(blankAgent(untitledName(taken), projectId, workspaceId)))
    } catch (e) { setTeamError(extractError(e, 'Could not make the agent.')) }
  }
  // Asked from the app for a team agent: back to the app's own page, which lists it.
  const toApp = () => ask.newTeam && !!groups.mineLink && (window.location.assign(MINE_PATH.agents), true)
  // Save and start runs it once, as Run it now does; a start that fails leaves it made, with Run it now.
  const finishSetup = async (id: number, patch: { name: string; instructions: string }, run: boolean) => {
    const saved = await service.updateAgent(id, patch)
    setAgents(rows => rows.map(a => a.id === saved.id ? saved : a))
    const ran = run ? await service.startTurn(id, RUN_NOW).then(() => true, e => { setTeamError(`Saved, but its first run did not start: ${extractError(e, 'try Run it now.')}`); return false }) : false
    setSetupId(null)
    if (toApp()) return
    if (ran) void load()
  }
  // Cancel, or leaving its setup any other way, takes back an agent nothing was given yet (no
  // instructions, nothing starts it); one that has some just leaves its setup. True: taken back.
  const takeBack = async (agent: LocalAgent) => {
    const starts = (await agentsTriggerService.list()).some(t => t.agent_id === agent.id || t.config.routes?.some(r => r.agent_id === agent.id))
    if (agent.instructions.trim() || agent.proactive || starts) return false
    await service.deleteAgent(agent.id)
    loads.current++
    setAgents(rows => rows.filter(a => a.id !== agent.id))
    return true
  }
  const cancelSetup = async (agent: LocalAgent) => {
    try {
      if (!await takeBack(agent)) { setSetupId(null); toApp(); return }
      if (toApp()) return
      setSelectedId(null); setSetupId(null); setTemplate(null); setPage('gallery')
    } catch (e) { setTeamError(extractError(e, 'Could not cancel the new agent.')) }
  }
  useEffect(() => {
    if (setupId === null || (page === 'agent' && selectedId === setupId)) return
    const left = agents.find(a => a.id === setupId)
    setSetupId(null)
    if (left) takeBack(left).catch(e => setTeamError(extractError(e, 'Could not take back the new agent.')))
  }, [page, selectedId, setupId])
  const start = (key: string | null) => { setTemplate(key); setPage(askFirst ? 'ask' : 'gallery') }
  // A cloud agent is made on the Varic server; one here, from this page's gallery.
  const pickRuns = (where: Runs) => {
    if (where === 'cloud') { void openTeam(newTeamAgentPath(template)).then(setTeamError); setPage('home') }
    else setPage('gallery')
  }
  const toTriggers = () => { setTriggerAgent(null); setTriggerId(null); setPage('triggers') }
  const agentPage = page === 'agent' && !!selected
  // Home is full width; every other page keeps the list on the left.
  const rail = page === 'agent' ? agentPage : page !== 'home'
  const center = page === 'ask' ? <Box maxW="760px" w="100%" mx="auto" p="28px 32px 40px"><RunsChoice workspace={wsName} onPick={pickRuns} onCancel={home} /></Box>
    : page === 'connections' ? slackScope && <>
      <Button variant="ghost" size="sm" mx="32px" mt="16px" px="0" color="fg.muted" fontWeight={500} onClick={back}>
        <ChevronLeft size={14} />Back to {selected?.name ?? 'agents'}</Button>
      <TriggerConnections key={projectId} scope={slackScope} /></>
    : page === 'triggers' ? <TriggersView contextAgent={triggerAgent} backTo={selected?.name} onBack={back} onChanged={refreshTriggers} agents={agents} initialId={triggerId}
      onRun={(agentId, turnId) => open(agentId, turnId)} onConnections={() => setPage('connections')} />
    : page === 'gallery' ? <TemplateGallery key={`${projectId}:${template}`} scope={here} runs={runs} workspace={wsName} initial={template}
      onClose={home} onBlank={() => void blank()} onConnections={() => setPage('connections')}
      onMade={agent => { setAgents(rows => [agent, ...rows.filter(a => a.id !== agent.id)]); void refreshTriggers() }}
      onOpen={setUp} />
    : agentPage ? <AgentDetail key={selected.id} agent={selected} workspace={wsName} health={health} onCheck={loadHealth}
      setup={setupId === selected.id ? { onSave: (patch, run) => finishSetup(selected.id, patch, run), onCancel: () => void cancelSetup(selected) } : undefined}
      onResetFocus={() => setFocusTurn(undefined)} focusTurn={focusTurn}
      agents={agents} failed={failedTriggers} onTriggersChanged={refreshTriggers}
      onRun={(agentId, turnId) => open(agentId, turnId)}
      triggers={triggerRows && triggerRows.filter(t => t.agent_id === selected.id || t.config.routes?.some(r => r.agent_id === selected.id))}
      onTrigger={id => { setTriggerAgent(selected); setTriggerId(id); setPage('triggers') }}
      onSaved={saved => setAgents(rows => rows.map(a => a.id === saved.id ? saved : a))} onRefresh={load}
      onDelete={async () => {
        setKept(await service.deleteAgent(selected.id))
        home()
        await load()
      }} />
    : loading ? <PageSkeleton />
    : <Home agents={agents} triggers={triggerRows} health={health} scope={here} own={runs} workspace={wsName} team={team}
      mineLink={groups.mineLink && !projectId ? MINE_PATH.agents : undefined} triggerCount={triggerCount} triggerFailed={triggerFailed}
      onOpen={id => open(id)} onTeam={id => void openTeam(teamAgentPath(id)).then(setTeamError)} onNew={() => start(null)} onTriggers={toTriggers} onUse={start} />
  return <Flex direction="column" h="100%" minH="0" color="fg.default" bg="bg.canvas" layerStyle="ground">
    {healthError && <Flex p="14px" bg="warning.subtle" gap="12px" align="center" role="status">
      <Text flex="1">{healthError || health?.message || 'Pi is not installed on this computer.'}</Text>
      <Button variant="ghost" onClick={() => void loadHealth()}>Check again</Button>
    </Flex>}
    {error && <Flex p="12px" gap="12px"><Text role="alert" color="danger.solid">{error}</Text>
      <Button variant="ghost" onClick={() => void load()}>Retry</Button></Flex>}
    {kept.length > 0 && <Flex p="12px" gap="12px" align="center" bg="info.subtle" role="status">
      <Text flex="1">The deleted agent’s work is still in your repo: {kept.map(k => k.path ? `${k.path} (branch ${k.branch})` : `branch ${k.branch}`).join(', ')}.</Text>
      <Button variant="ghost" onClick={() => setKept([])}>Dismiss</Button></Flex>}
    {teamError && <Text role="alert" p="12px 16px" color="danger.solid">{teamError}</Text>}
    <Flex flex="1" minH="0" overflow="auto" direction={{ base: 'column', md: 'row' }}>
      {rail && <AgentList agents={agents} agentTriggers={triggerRows} selectedId={agentPage ? selectedId : null} loading={loading}
        connections={page === 'connections'} onConnections={() => setPage('connections')} triggerCount={triggerCount} triggerTotal={loading || !triggerRows ? null : projectTriggers.length} failed={triggerFailed}
        triggers={page === 'triggers'} onTriggers={toTriggers}
        team={team} onTeam={id => void openTeam(teamAgentPath(id)).then(setTeamError)}
        own={runs}
        mineLink={groups.mineLink && !projectId ? MINE_PATH.agents : undefined}
        onHome={home} onNew={() => start(null)} onSelect={id => open(id)} />}
      <Box flex="1" minW="0" p={0} overflowY="auto">{center}</Box>
    </Flex>
  </Flex>
}
