// Agents Home: every agent as a sentence row, grouped by where it runs, what needs you, and the
// ready-made agents. The tab lands here when no agent is open.
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Plus, Zap } from '@varic/ui/icons'
import type { AgentScope, AgentsHealth, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import { MineLink } from '../../../../components/TeamGroups'
import type { TeamState } from '../../../../utils/teamRows'
import type { TeamAgent } from '../AgentList'
import { startsWhen } from '../AgentRailRow'
import { setupNeeded } from '../AgentSetup'
import { GetAgentsRunning } from '../GetAgentsRunning'
import { flagOf, homeSummary, nowLine, outcomeLine, waitsOnYou } from '../homeRows'
import { RUNS } from '../runsWhere'
import { firstLine } from '../runRows'
import { agentScope, scopeKey } from '../agentScope'
import type { Runs } from '../runsWhere'
import { HomeRow } from './HomeRow'
import type { HomeRowData } from './HomeRow'
import { ReadyMade } from './ReadyMade'
import { useHomeData } from './useHomeData'

interface HomeProps {
  agents: LocalAgent[]
  triggers: AgentTrigger[] | null
  health: AgentsHealth | null
  scope: AgentScope
  own: Runs
  workspace: string
  team?: TeamState<TeamAgent, unknown>
  mineLink?: string
  triggerCount: number
  triggerFailed: boolean
  onOpen: (id: number) => void
  onTeam: (id: number) => void
  onNew: () => void
  onTriggers: () => void
  onUse: (template: string) => void
}

// Its instructions' first sentence, markdown dropped.
export const does = (a: Pick<LocalAgent, 'instructions'>) => {
  const first = firstLine(a.instructions).split(/\.(?=\s|$)/)[0].trim()
  return first ? first.replace(/^./, c => c.toLowerCase()) : 'no instructions yet'
}

function Section({ runs, sub, empty, children }: { runs: Runs; sub: string; empty: boolean; children?: ReactNode }) {
  const { Icon } = RUNS[runs]
  return <Box as="section" aria-label={runs === 'cloud' ? 'In the cloud' : 'On this computer'}>
    <Flex as="h2" align="center" gap="6px" pb="6px" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.muted">
      <Icon size={13} aria-hidden />{runs === 'cloud' ? 'In the cloud' : 'On this computer'}
      <Text as="span" fontSize="12px" fontWeight={400} letterSpacing="0" textTransform="none">· {sub}</Text></Flex>
    {empty ? <Text py="10px" fontSize="13.5px" color="fg.muted" borderTopWidth="1px" borderColor="border.subtle">
      {runs === 'cloud' ? 'Nothing runs in the cloud yet.' : 'Nothing runs on this computer yet.'}</Text> : children}
  </Box>
}

export function Home({ agents, triggers, health, scope, own, workspace, team, mineLink, triggerCount, triggerFailed, onOpen, onTeam, onNew, onTriggers, onUse }: HomeProps) {
  const sorted = [...agents.filter(a => a.name === 'General'), ...agents.filter(a => a.name !== 'General')]
  const data = useHomeData(sorted)
  const bot = pageHandle()
  const startedBy = (id: number) => (triggers ?? []).filter(t => t.agent_id === id || t.config.routes?.some(r => r.agent_id === id))
  const mine: (HomeRowData & { id: number })[] = sorted.map(a => {
    const steps = data.stepsOf(a)
    const setup = setupNeeded(a, data.providersOf(a), health)
    return { id: a.id, name: a.name, builtIn: a.name === 'General', when: startsWhen(a, startedBy(a.id), bot), does: does(a),
      outcome: outcomeLine(a, steps && nowLine(steps)), working: a.working, last: a.last_turn,
      flag: flagOf(a, setup, !!steps && waitsOnYou(steps)), usage: data.usage[a.id] ?? null }
  })
  const teamRows: (HomeRowData & { id: number })[] = team?.kind === 'ready' ? team.rows.map(t => {
    const a = { working: t.working ?? 0, waiting: t.waiting, last_turn: t.last_turn ?? null }
    return { id: t.id, name: t.name, outcome: outcomeLine(a), working: a.working, last: a.last_turn, flag: flagOf(a, null, false) }
  }) : []
  const every = [...mine, ...teamRows]
  const summary = homeSummary(every.length, every.filter(r => r.working).length, every.filter(r => r.flag).length)
  const ownRows = mine.map(r => <HomeRow key={r.id} row={r} onOpen={() => onOpen(r.id)} />)
  // The strip checks where the listed agents run, so it can't contradict their rows; with none, or
  // several places, where a new one would be made.
  const places = new Map(agents.map(a => { const s = agentScope(a); return [scopeKey(s), s] as const }))
  const readiness = places.size === 1 ? [...places.values()][0] : scope
  const cloudSub = `on ${workspace || 'your workspace'}’s worker · your team can use them`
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
    {own === 'computer'
      ? <>{team && team.kind !== 'none' && <Section runs="cloud" sub={cloudSub} empty={team.kind === 'ready' && !teamRows.length}>
          {team.kind === 'ready' ? teamRows.map(r => <HomeRow key={r.id} row={r} onOpen={() => onTeam(r.id)} />)
            : <Text px="12px" py="10px" fontSize="13px" color="fg.muted" role="status">{team.kind === 'loading' ? 'Loading…' : team.text}</Text>}
        </Section>}
        <Section runs="computer" sub="only you" empty={!mine.length}>{ownRows}</Section></>
      : <><Section runs="cloud" sub={cloudSub} empty={!mine.length}>{ownRows}</Section>
        {mineLink && <Section runs="computer" sub="only you" empty={false}><MineLink path={mineLink} /></Section>}</>}
    <ReadyMade scope={scope} onUse={onUse} />
  </Flex>
}
