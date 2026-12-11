import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, Text } from '@varic/ui'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentInput, AgentScope, AgentsHealth, KeptWork, LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { AgentList } from './AgentList'
import { AgentForm } from './AgentForm'
import { AgentDetail } from './AgentDetail'
import { TriggerConnections } from './TriggerConnections'
import { agentsTriggerService, type SlackScope } from '../../../services/agentsTriggerService'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { latestFailures } from './triggerPresentation'
import { TriggersView } from './TriggersView'
import { GetAgentsRunning } from './GetAgentsRunning'
import { TemplateGallery } from './TemplateGallery'
import { useActiveWorkspace } from '../../../hooks/useActiveWorkspaceId'
import { hasCloudAccount, useCloudAccount } from '../../../auth/useCloudAccount'
import { hostWhere, useTeamRows } from '../../../hooks/useTeamRows'
import { groupsFor, hostedAsk, MINE_PATH, NEW_TEAM_AGENT_PATH, teamAgentPath } from '../../../utils/teamRows'
import type { TeamAgent } from './AgentList'
import { openTeam } from '../WorkspaceSettings/teamOpen'
import { RunsChoice } from './runsWhere'
import type { Runs } from './runsWhere'

// `projectId` 0: every agent of the workspace the person is in.
interface AgentsLocalTabProps { projectId: number }

const pickKey = (projectId: number) => `varic.agents.selected.${projectId}`
function remembered(projectId: number) {
  try { return Number(localStorage.getItem(pickKey(projectId))) || null } catch { return null }
}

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
  const [asking, setAsking] = useState(false)
  const [teamError, setTeamError] = useState('')
  const slackScope = useMemo((): SlackScope | null => (projectId ? { project_id: projectId } : workspaceId != null ? { workspace_id: workspaceId } : workspaceId === null ? {} : null),
    [projectId, workspaceId])
  const here = useMemo<AgentScope>(() => (projectId ? { project_id: projectId } : { workspace_id: workspaceId ?? null, box_id: null }),
    [projectId, workspaceId])
  const [connections, setConnections] = useState(false)
  const [triggerAgent, setTriggerAgent] = useState<LocalAgent | null>(null)
  const [triggerRows, setTriggerRows] = useState<AgentTrigger[] | null>(null)
  const [failedTriggers, setFailedTriggers] = useState(new Set<number>())
  const refreshTriggers = useCallback(async () => {
    try { const [rows, fires] = await Promise.all([agentsTriggerService.list(), agentsTriggerService.fires()]); setTriggerRows(rows); setFailedTriggers(latestFailures(fires)) }
    catch { }
  }, [])
  useEffect(() => { void refreshTriggers(); const timer = window.setInterval(() => void refreshTriggers(), 5000); return () => window.clearInterval(timer) }, [refreshTriggers])
  const [triggers, setTriggers] = useState(false)
  const [triggerId, setTriggerId] = useState<number | 'new' | null>(null)
  const [focusTurn, setFocusTurn] = useState<number>()
  const [agents, setAgents] = useState<LocalAgent[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [form, setForm] = useState<'new' | 'edit' | null>(null)
  const [gallery, setGallery] = useState(ask.newTeam)
  const [picked, setPicked] = useState(false)
  const [draft, setDraft] = useState<{ agentId: number; text: string } | null>(null)
  const [health, setHealth] = useState<AgentsHealth | null>(null)
  const [healthError, setHealthError] = useState('')
  const [error, setError] = useState('')
  const [kept, setKept] = useState<KeptWork[]>([])
  const [loading, setLoading] = useState(true)
  const load = useCallback(async () => {
    try {
      const rows = (await service.listAgents()).filter(a => projectId ? a.project_id === projectId : workspaceId == null || a.workspace_id === workspaceId)
      setAgents(rows)
      setSelectedId(id => [id, ask.agent, remembered(projectId)].find(r => rows.some(a => a.id === r))
        ?? rows.find(a => a.name === 'General')?.id ?? rows[0]?.id ?? null)
      setError('')
    } catch (e) { setError(extractError(e, 'Could not load agents.')) }
    finally { setLoading(false) }
  }, [projectId, workspaceId, ask.agent])
  const loadHealth = useCallback(async () => {
    try { setHealth(await service.health()); setHealthError('') }
    catch (e) { setHealthError(extractError(e, 'Could not reach the local orchestrator.')) }
  }, [])
  useEffect(() => { void load(); void loadHealth(); const timer = window.setInterval(() => void load(), 5000); return () => window.clearInterval(timer) }, [load, loadHealth])
  const selected = agents.find(a => a.id === selectedId)
  useEffect(() => {
    if (selected && picked) try { localStorage.setItem(pickKey(projectId), String(selected.id)) } catch { /* private window */ }
  }, [selected, picked, projectId])
  const landing = !loading && !picked && !agents.some(a => a.name !== 'General') && remembered(projectId) === null
  // New agent and the first-visit gallery ask the same question first: in the cloud, or on this computer.
  const askFirst = groups.ask && !projectId
  const idle = !form && !triggers && !connections
  const showGallery = idle && (gallery || (landing && !askFirst))
  const showAsk = asking || (idle && !gallery && landing && askFirst)
  const mine = new Set(agents.map(a => a.id))
  const projectTriggers = (triggerRows ?? []).filter(t => mine.has(t.agent_id))
  const save = async (input: AgentInput) => {
    const saved = form === 'edit' && selected
      ? await service.updateAgent(selected.id, input) : await service.createAgent(input)
    setAgents(rows => [saved, ...rows.filter(a => a.id !== saved.id)])
    setSelectedId(saved.id)
    setPicked(true)
    setForm(null)
    // Asked from the app for a team agent: back to the app's own page, which lists it.
    if (ask.newTeam && groups.mineLink) window.location.assign(MINE_PATH.agents)
  }
  const openGallery = () => { setConnections(false); setForm(null); setTriggers(false); setGallery(true) }
  // A cloud agent is made on the Varic server; one here, from this page's gallery.
  const pickRuns = (where: Runs) => {
    setAsking(false)
    if (where === 'cloud') void openTeam(NEW_TEAM_AGENT_PATH).then(setTeamError)
    else openGallery()
  }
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
    <Flex flex="1" minH="0" overflow="auto" direction={{ base: 'column', md: 'row' }}>
      <AgentList agents={agents} selectedId={form === 'new' ? null : selectedId} loading={loading}
        connections={connections} onConnections={() => { setConnections(true); setTriggers(false); setForm(null); setGallery(false) }} triggerCount={projectTriggers.filter(t => t.enabled).length} triggerTotal={loading || !triggerRows ? null : projectTriggers.length} failed={projectTriggers.some(t => failedTriggers.has(t.id))}
        triggers={triggers} onTriggers={() => { setConnections(false); setTriggerAgent(null); setTriggers(true); setTriggerId(null); setForm(null); setGallery(false) }}
        team={team} onTeam={id => void openTeam(teamAgentPath(id)).then(setTeamError)}
        own={runs}
        mineLink={groups.mineLink && !projectId ? MINE_PATH.agents : undefined}
        onNew={() => askFirst ? setAsking(true) : openGallery()} onSelect={id => { setConnections(false); setSelectedId(id); setFocusTurn(undefined); setForm(null); setTriggers(false); setGallery(false); setPicked(true); setDraft(null) }} />
      <Box flex="1" minW="0" p={0} overflowY="auto">
        {showAsk && <Box p="16px"><RunsChoice workspace={wsName} onPick={pickRuns} onCancel={() => { setAsking(false); setPicked(true) }} /></Box>}
        {teamError && <Text role="alert" p="12px 16px" color="danger.solid">{teamError}</Text>}
        {!form && !triggers && !connections && <GetAgentsRunning scope={here} health={health} />}
        {connections ? (slackScope && <TriggerConnections key={projectId} scope={slackScope} />) : triggers ? <TriggersView contextAgent={triggerAgent} onBack={() => { setTriggers(false); setPicked(true) }} onChanged={refreshTriggers} agents={agents} projectId={projectId} initialId={triggerId} onRun={(agentId, turnId) => { setSelectedId(agentId); setFocusTurn(turnId); setTriggers(false); setPicked(true) }}
          onConnections={() => { setTriggers(false); setConnections(true) }} /> : showGallery ? <TemplateGallery key={projectId} scope={here} runs={runs} workspace={wsName}
          onClose={agents.length ? () => { setGallery(false); setPicked(true) } : undefined}
          onBlank={() => { setGallery(false); setForm('new') }} onConnections={() => { setGallery(false); setConnections(true) }}
          onMade={agent => { setAgents(rows => [agent, ...rows.filter(a => a.id !== agent.id)]); setGallery(true); void refreshTriggers() }}
          onOpen={(agent, text) => {
            if (ask.newTeam && groups.mineLink) { window.location.assign(MINE_PATH.agents); return }
            setSelectedId(agent.id); setDraft(text ? { agentId: agent.id, text } : null); setGallery(false); setPicked(true) }} /> : form ? <AgentForm key={form === 'edit' ? selectedId : 'new'} agent={form === 'edit' ? selected : undefined}
          projectId={projectId} workspaceId={workspaceId} workspace={wsName} onSave={save} onClose={() => setForm(null)} />
          : selected ? <AgentDetail key={selected.id} agent={selected} workspace={wsName} draft={draft?.agentId === selected.id ? draft.text : undefined} onDraftSent={() => setDraft(null)} health={health} onCheck={loadHealth} onResetFocus={() => setFocusTurn(undefined)} onNew={() => setForm('new')} focusTurn={focusTurn}
            triggers={triggerRows && triggerRows.filter(t => t.agent_id === selected.id || t.config.routes?.some(r => r.agent_id === selected.id))}
            onTrigger={id => { setTriggerAgent(selected); setTriggerId(id); setTriggers(true) }}
            onEdit={() => setForm('edit')} onRefresh={load}
            onDelete={async () => {
              setKept(await service.deleteAgent(selected.id))
              await load()
            }} /> : <Text p="28px" color="fg.muted">Choose an agent or create one to start a turn.</Text>}
      </Box>
    </Flex>
  </Flex>
}
