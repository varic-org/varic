// Agents Home: every agent as a sentence row, what needs you, and the
// ready-made agents. The tab lands here when no agent is open.
import { Box, Button, Flex, Text } from '@varic/ui'
import { Plus, Zap } from '@varic/ui/icons'
import type { AgentScope, AgentsHealth, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import { startsWhen } from '../AgentRailRow'
import { setupNeeded } from '../AgentSetup'
import { EXTENSION_LABEL, isExtensionBuilder } from '../extensionBuilder'
import { GetAgentsRunning } from '../GetAgentsRunning'
import { flagOf, homeSummary, nowLine, outcomeLine, waitsOnYou } from '../homeRows'
import { firstLine } from '../runRows'
import { agentScope, scopeKey } from '../agentScope'
import { HomeRow } from './HomeRow'
import type { HomeRowData } from './HomeRow'
import { ReadyMade } from './ReadyMade'
import { useHomeData } from './useHomeData'

interface HomeProps {
  agents: LocalAgent[]
  triggers: AgentTrigger[] | null
  health: AgentsHealth | null
  scope: AgentScope
  triggerCount: number
  triggerFailed: boolean
  onOpen: (id: number) => void
  onNew: () => void
  onTriggers: () => void
  onUse: (template: string) => void
}

// Its instructions' first sentence, markdown dropped.
export const does = (a: Pick<LocalAgent, 'instructions'>) => {
  const first = firstLine(a.instructions).split(/\.(?=\s|$)/)[0].trim()
  return first ? first.replace(/^./, c => c.toLowerCase()) : 'no instructions yet'
}

export function Home({ agents, triggers, health, scope, triggerCount, triggerFailed, onOpen, onNew, onTriggers, onUse }: HomeProps) {
  const sorted = [...agents.filter(a => a.name === 'General'), ...agents.filter(a => a.name !== 'General')]
  const data = useHomeData(sorted)
  const bot = pageHandle()
  const startedBy = (id: number) => (triggers ?? []).filter(t => t.agent_id === id || t.config.routes?.some(r => r.agent_id === id))
  const mine: (HomeRowData & { id: number })[] = sorted.map(a => {
    const steps = data.stepsOf(a)
    const setup = setupNeeded(a, data.providersOf(a), health)
    return { id: a.id, name: a.name, builtIn: a.name === 'General', label: isExtensionBuilder(a) ? EXTENSION_LABEL : undefined, when: startsWhen(a, startedBy(a.id), bot), does: does(a),
      outcome: outcomeLine(a, steps && nowLine(steps)), working: a.working, last: a.last_turn,
      flag: flagOf(a, setup, !!steps && waitsOnYou(steps)), usage: data.usage[a.id] ?? null }
  })
  const summary = homeSummary(mine.length, mine.filter(r => r.working).length, mine.filter(r => r.flag).length)
  const ownRows = mine.map(r => <HomeRow key={r.id} row={r} onOpen={() => onOpen(r.id)} />)
  // The strip checks where the listed agents run, so it can't contradict their rows; with none, or
  // several places, where a new one would be made.
  const places = new Map(agents.map(a => { const s = agentScope(a); return [scopeKey(s), s] as const }))
  const readiness = places.size === 1 ? [...places.values()][0] : scope
  return <Flex direction="column" gap="24px" maxW="1040px" w="100%" mx="auto" px="32px" py="24px">
    <Flex align="flex-start" gap="10px" wrap="wrap">
      <Box flex="1" minW="0">
        <Text as="h1" fontSize="24px" fontWeight={600} letterSpacing="-0.01em">Agents</Text>
        <Text fontSize="13.5px" color="fg.muted" mt="4px">{summary}</Text>
      </Box>
      <Button variant="outline" onClick={onTriggers}><Zap size={15} />Triggers
        <Text as="span" fontSize="12px" color="fg.muted">{triggerCount} on</Text>
        {triggerFailed && <Box w="7px" h="7px" borderRadius="full" bg="danger.solid" role="img" aria-label="A trigger last failed" />}</Button>
      <Button onClick={onNew}><Plus size={15} />New agent</Button>
    </Flex>
    <GetAgentsRunning scope={readiness} health={health} />
    <Box as="section" aria-label="Your agents">{mine.length ? ownRows
      : <Text py="10px" fontSize="13.5px" color="fg.muted" borderTopWidth="1px" borderColor="border.subtle">No agents yet.</Text>}</Box>
    <ReadyMade scope={scope} onUse={onUse} />
  </Flex>
}
