// Agents Home: your agents as a list, the ones that need you first, over the ready-made agents as
// tiles. The tab lands here when no agent is open.
import { Box, Button, Flex, Text } from '@varic/ui'
import { Plus, Zap } from '@varic/ui/icons'
import type { AgentScope, AgentsHealth, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import { startsWhen } from '../AgentRailRow'
import { setupNeeded } from '../AgentSetup'
import { EXTENSION_LABEL, isExtensionBuilder } from '../extensionBuilder'
import { GetAgentsRunning } from '../GetAgentsRunning'
import { flagOf, homeSummary, rowLine, rowState, waitsOnYou, week } from '../homeRows'
import { agentScope, scopeKey } from '../agentScope'
import { stamp, triggerApp } from '../triggerPresentation'
import { HomeRow } from './HomeRow'
import type { Face, HomeRowData } from './HomeRow'
import { ReadyMade } from './ReadyMade'
import { useHomeData } from './useHomeData'

interface HomeProps {
  agents: LocalAgent[]
  triggers: AgentTrigger[] | null
  health: AgentsHealth | null
  scope: AgentScope
  triggerFailed: boolean
  onOpen: (id: number) => void
  onNew: () => void
  onTriggers: () => void
  onUse: (template: string) => void
}

// Past this many agents the rows close up, so the ready-made ones stay in reach.
const ROOMY = 4

const faceOf = (a: LocalAgent, first: AgentTrigger | undefined): Face =>
  !first ? (a.proactive ? 'schedule' : 'chat') : first.config.github ? 'github' : first.kind

export function Home({ agents, triggers, health, scope, triggerFailed, onOpen, onNew, onTriggers, onUse }: HomeProps) {
  const data = useHomeData(agents)
  const bot = pageHandle()
  const startedBy = (id: number) => (triggers ?? []).filter(t => t.agent_id === id || t.config.routes?.some(r => r.agent_id === id))
  const mine: (HomeRowData & { id: number; needsYou: boolean })[] = agents.map(a => {
    const steps = data.stepsOf(a), by = startedBy(a.id), last = a.last_turn
    const flag = flagOf(a, setupNeeded(a, data.providersOf(a), health), !!steps && waitsOnYou(steps))
    // General's own line also says what it is for; on its row only what starts it counts.
    const when = startsWhen({ ...a, name: '' }, by, bot)
    return { id: a.id, needsYou: !!flag, name: a.name, face: faceOf(a, by[0]), app: by[0] && triggerApp(by[0]),
      label: isExtensionBuilder(a) ? EXTENSION_LABEL : undefined, line: rowLine(a, flag, when, steps), ...rowState(a, flag), week: week(data.usage[a.id]),
      time: stamp(last && (last.ended_at ?? last.started_at)) }
  })
  const rank = (r: { needsYou: boolean; name: string }) => r.needsYou ? 0 : r.name === 'General' ? 1 : 2
  const rows = [...mine].sort((a, b) => rank(a) - rank(b))
  const summary = homeSummary(agents.filter(a => a.working).length, mine.filter(r => r.needsYou).length)
  // The strip checks where the listed agents run, so it can't contradict their rows; with none, or
  // several places, where a new one would be made.
  const places = new Map(agents.map(a => { const s = agentScope(a); return [scopeKey(s), s] as const }))
  const readiness = places.size === 1 ? [...places.values()][0] : scope
  return <Flex direction="column" minH="100%">
    <Flex direction="column" gap="22px" maxW="1104px" w="100%" mx="auto" px="32px" pt="36px" pb="40px">
      <Flex align="center" gap="10px" wrap="wrap">
        <Flex flex="1 1 260px" align="baseline" columnGap="16px" wrap="wrap">
          <Text as="h1" textStyle="display" fontSize="36px" whiteSpace="nowrap">Your agents</Text>
          {summary && <Text fontSize="15px" fontWeight={500} color="fg.muted">{summary}</Text>}
        </Flex>
        <Button size="lg" variant="ghost" onClick={onTriggers}><Zap size={16} />Triggers
          {triggerFailed && <Box w="7px" h="7px" borderRadius="full" bg="danger.solid" role="img" aria-label="A trigger last failed" />}</Button>
        <Button size="lg" onClick={onNew}><Plus size={16} />New agent</Button>
      </Flex>
      <GetAgentsRunning scope={readiness} health={health} />
      <Box as="section" aria-label="Your agents" borderWidth="1px" borderColor="border.default" borderRadius="14px" bg="bg.surface" boxShadow="sm" overflow="hidden">
        {rows.length ? <Box as="ul" listStyleType="none">{rows.map((r, i) => <Box as="li" key={r.id} borderTopWidth={i ? '1px' : '0'} borderColor="border.subtle">
          <HomeRow row={r} tall={rows.length <= ROOMY} onOpen={() => onOpen(r.id)} /></Box>)}</Box>
          : <Text p="20px" fontSize="14px" color="fg.muted">No agents yet.</Text>}
      </Box>
    </Flex>
    <ReadyMade scope={scope} used={new Set(agents.map(a => a.template).filter(Boolean))} onUse={onUse} />
  </Flex>
}
