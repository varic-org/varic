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
import { clearSaved, hasSaved, hasWork, readSaved, readSetup, workedOn, writeSaved, writeSetup } from './AiCreate/saved'
import { DiscardDialog } from './AiCreate/DiscardDialog'

// `projectId` 0: every agent of the workspace the person is in.
interface AgentsLocalTabProps { projectId: number }

// With Create via AI open, the form and the panel take the room the agent list had on a narrow window.
const NARROW_HIDES = { '@media (max-width: 1399px)': { display: 'none' } }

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
  const [search, setSearch] = useSearchParams()
  const ask = useMemo(() => hostedAsk(`?${search.toString()}`), [search])
  const [teamError, setTeamError] = useState('')
  const slackScope = useMemo((): SlackScope | null => (projectId ? { project_id: projectId } : workspaceId != null ? { workspace_id: workspaceId } : workspaceId === null ? {} : null),
    [projectId, workspaceId])
  const here = useMemo<AgentScope>(() => (projectId ? { project_id: projectId } : { workspace_id: workspaceId ?? null, box_id: null }),
    [projectId, workspaceId])
  // A setup left open by a reload or another tab: back on that agent, unless the address names another.
  const [left] = useState(readSetup)
  const [first] = useState(ask.agent ?? (ask.newTeam ? null : left))
  const [page, setPage] = useState<Page>(first !== null ? 'agent' : ask.newTeam ? 'gallery' : 'home')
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
  const [selectedId, setSelectedId] = useState<number | null>(first)
  // The agent just made by Start blank or Use, open on its setup.
  const [setupId, setSetupId] = useState<number | null>(first !== null && (first === left || hasSaved(first)) ? first : null)
  // The setup open last, until leaving it is settled.
  const lastSetup = useRef(left)
  // Counts setups come back to: each opens from what was saved, not from the page it replaces.
  const [visit, setVisit] = useState(0)
  const [discarding, setDiscarding] = useState<LocalAgent | null>(null)
  // The address names the agent being set up, so a reload comes back to it and not to an older link's.
  // The server's page inside the app keeps the name: without one that page closes.
  const named = useRef(false)
  useEffect(() => {
    writeSetup(setupId)
    if (setupId === null && (!named.current || groups.mineLink)) return
    named.current = setupId !== null
    setSearch(q => {
      const next = new URLSearchParams(q)
      if (setupId === null) ['agent', 'new', 'template'].forEach(k => next.delete(k))
      else next.set('agent', String(setupId))
      return next
    }, { replace: true })
  }, [setupId])
  // The app sends this page to a new team agent by its address alone, with no reload: a setup left open
  // is left as by any other way out. With an agent in it, the address is that agent's setup.
  const askedNew = ask.newTeam && ask.agent === null ? search.toString() : ''
  useEffect(() => {
    if (askedNew) { setTemplate(ask.template); setSelectedId(null); setPage('gallery') }
  }, [askedNew])
  // Its chat and typing go only when it is saved, cancelled or deleted.
  const endSetup = (id: number) => { clearSaved(id); setSetupId(null) }
  const [aiOpen, setAiOpen] = useState(false)
  const [health, setHealth] = useState<AgentsHealth | null>(null)
  const [healthError, setHealthError] = useState('')
  const [error, setError] = useState('')
  const [kept, setKept] = useState<KeptWork[]>([])
  const [loading, setLoading] = useState(true)
  // The place `agents` was last listed for: only a list of the place shown now says an agent is gone.
  const [listed, setListed] = useState<string | null>(null)
  const listing = `${projectId}:${workspaceId}`
  const place = useRef(listing)
  place.current = listing
  // A list counts when nothing asked for later was shown yet, so one slower than the poll still does;
  // never one of another place, nor one asked for before this page added or took back an agent.
  const loads = useRef(0)
  const shown = useRef(0)
  const changedHere = () => { shown.current = loads.current }
  const load = useCallback(async () => {
    const mine = ++loads.current
    const counts = () => place.current === listing && mine > shown.current && !!(shown.current = mine)
    try {
      const rows = await service.listAgents()
      if (!counts()) return
      setListed(listing)
      setAgents(rows.filter(a => projectId ? a.project_id === projectId : workspaceId == null || a.workspace_id === workspaceId))
      setError('')
    } catch (e) {
      if (!counts()) return
      setError(extractError(e, 'Could not load agents.'))
    }
    setLoading(false)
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
  // A run opens in the agent's chats; the agent itself, on the setup it was left in, if any.
  const open = (id: number, turn?: number) => {
    if (turn !== undefined) { if (id === setupId) { writeSaved(id, { changed: true }); setSetupId(null) } }
    else if (id !== setupId && hasSaved(id)) { setSetupId(id); setVisit(n => n + 1) }
    setSelectedId(id); setFocusTurn(turn); setPage('agent')
  }
  const home = () => { setSelectedId(null); setPage('home') }
  const back = () => setPage(selected ? 'agent' : 'home')
  // Made at once, where it was asked for, and opened on its setup with the inspector beside it.
  const setUp = (agent: LocalAgent) => {
    changedHere()
    writeSaved(agent.id, { asMade: agent })
    setAgents(rows => [agent, ...rows.filter(a => a.id !== agent.id)]); open(agent.id)
  }
  const drop = (id: number) => {
    changedHere()
    setAgents(rows => rows.filter(a => a.id !== id))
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
    // The triggers Create via AI added wait, off, for this.
    const waiting = new Set(readSaved(id).waiting ?? [])
    if (run && waiting.size) {
      try {
        const off = (await agentsTriggerService.list()).filter(t => waiting.has(t.id) && !t.enabled)
        await Promise.all(off.map(t => agentsTriggerService.update(t.id, { enabled: true })))
      } catch (e) { setTeamError(`Saved, but its triggers are not all on: ${extractError(e, 'use the switches under Starts when.')}`) }
      void refreshTriggers()
    }
    const ran = run ? await service.startTurn(id, RUN_NOW).then(() => true, e => { setTeamError(`Saved, but its first run did not start: ${extractError(e, 'try Run it now.')}`); return false }) : false
    endSetup(id)
    if (toApp()) return
    if (ran) void load()
  }
  // An agent nobody worked on is deleted by the server, which judges it as it does. Work in any
  // window, a refusal or no answer keeps it.
  const takeBack = async (agentId: number) => {
    const { asMade } = readSaved(agentId)
    return !!asMade && !asMade.template && !workedOn(agentId) && await service.deleteUntouched(agentId, asMade).catch(() => false)
  }
  // A setup left by going elsewhere takes back an agent nobody worked on. Any other stays, and
  // opening it comes back to its setup.
  const leave = async (agentId: number) => {
    if (!await takeBack(agentId)) return
    clearSaved(agentId)
    drop(agentId)
  }
  const cancelled = (agentId: number) => {
    endSetup(agentId)
    drop(agentId)
    if (toApp()) return
    setSelectedId(null); setTemplate(null); setPage('gallery')
  }
  const discard = async (agent: LocalAgent) => {
    setDiscarding(null)
    if (agent.template) { endSetup(agent.id); toApp(); return }
    try { setKept(await service.deleteAgent(agent.id)) } catch (e) { setTeamError(extractError(e, 'Could not cancel the new agent.')); return }
    cancelled(agent.id)
  }
  const cancelSetup = async (agent: LocalAgent) => {
    if (!agent.template && await takeBack(agent.id)) cancelled(agent.id)
    else if (!agent.template || hasWork(readSaved(agent.id))) setDiscarding(agent)
    else await discard(agent)
  }
  // A setup is left for Home, a new agent or another agent, or when its agent is no longer in this
  // place: judged only once this place is listed. Its triggers' pages are still the setup's.
  useEffect(() => {
    if ((!projectId && workspaceId === undefined) || listed !== listing) return
    const on = setupId !== null && ['agent', 'triggers', 'connections'].includes(page) && selectedId === setupId && agents.some(a => a.id === setupId)
    const was = lastSetup.current ?? setupId
    lastSetup.current = on ? setupId : null
    if (setupId !== null && !on) {
      if (selectedId === setupId && page === 'agent') home()
      setSetupId(null)
    }
    if (was !== null && was !== lastSetup.current) void leave(was)
  }, [page, selectedId, setupId, agents, listed, listing])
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
      onClose={home} onBlank={() => void blank()}
      onMade={agent => { changedHere(); setAgents(rows => [agent, ...rows.filter(a => a.id !== agent.id)]); void refreshTriggers() }}
      onOpen={setUp} />
    : agentPage ? <AgentDetail key={`${selected.id}:${visit}`} agent={selected} workspace={wsName} health={health} onCheck={loadHealth}
      setup={setupId === selected.id ? { onSave: (patch, run) => finishSetup(selected.id, patch, run), onCancel: () => void cancelSetup(selected),
        runs, onAi: setAiOpen } : undefined}
      onResetFocus={() => setFocusTurn(undefined)} focusTurn={focusTurn}
      agents={agents} failed={failedTriggers} onTriggersChanged={refreshTriggers}
      onRun={(agentId, turnId) => open(agentId, turnId)}
      triggers={triggerRows && triggerRows.filter(t => t.agent_id === selected.id || t.config.routes?.some(r => r.agent_id === selected.id))}
      onTrigger={id => { setTriggerAgent(selected); setTriggerId(id); setPage('triggers') }}
      onSaved={saved => setAgents(rows => rows.map(a => a.id === saved.id ? saved : a))} onRefresh={load}
      onDelete={async () => {
        setKept(await service.deleteAgent(selected.id))
        clearSaved(selected.id)
        drop(selected.id)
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
    <DiscardDialog agent={discarding} onKeep={() => setDiscarding(null)} onDiscard={a => void discard(a)} />
    {teamError && <Text role="alert" p="12px 16px" color="danger.solid">{teamError}</Text>}
    <Flex flex="1" minH="0" overflow="auto" direction={{ base: 'column', md: 'row' }}>
      {rail && <Box display="contents" css={aiOpen && agentPage && setupId === selected?.id ? NARROW_HIDES : undefined}><AgentList agents={agents} agentTriggers={triggerRows} selectedId={agentPage ? selectedId : null} loading={loading}
        connections={page === 'connections'} onConnections={() => setPage('connections')} triggerCount={triggerCount} triggerTotal={loading || !triggerRows ? null : projectTriggers.length} failed={triggerFailed}
        triggers={page === 'triggers'} onTriggers={toTriggers}
        team={team} onTeam={id => void openTeam(teamAgentPath(id)).then(setTeamError)}
        own={runs}
        mineLink={groups.mineLink && !projectId ? MINE_PATH.agents : undefined}
        onHome={home} onNew={() => start(null)} onSelect={id => open(id)} /></Box>}
      <Box flex="1" minW="0" p={0} overflowY="auto">{center}</Box>
    </Flex>
  </Flex>
}
