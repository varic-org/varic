import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { ChevronLeft, Plug, Plus, Zap } from '@varic/ui/icons'
import type { AgentTurn, LocalAgent } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { Group, MineLink } from '../../../components/TeamGroups'
import type { TeamState } from '../../../utils/teamRows'
import { AgentRailRow, TeamRailRow } from './AgentRailRow'
import { RUNS } from './runsWhere'
import type { Runs } from './runsWhere'

/** A team agent as the Varic server lists it, read through the shell: its last run gives its outcome. */
export interface TeamAgent { id: number; name: string; working?: number; waiting?: number; last_turn?: AgentTurn | null }

interface AgentListProps {
  agents: LocalAgent[]
  /** Every trigger, for each row's "starts when" line; null while they load. */
  agentTriggers: AgentTrigger[] | null
  selectedId: number | null
  loading: boolean
  connections: boolean
  onConnections: () => void
  triggerCount: number
  triggerTotal: number | null
  failed: boolean
  triggers: boolean
  onTriggers: () => void
  onSelect: (id: number) => void
  onNew: () => void
  /** Back to Home, every agent at a glance. */
  onHome?: () => void
  /** The desktop app's own page: the team's agents, which open on the Varic server. */
  team?: TeamState<TeamAgent, unknown>
  onTeam?: (id: number) => void
  /** Where this page's own agents run: on this computer on the app, else in the cloud. */
  own: Runs
  /** The hosted page in the app's window: one row back to this computer's agents. */
  mineLink?: string
}

function NavRow({ on, icon, label, children, onClick }: { on: boolean; icon: ReactNode; label: string; children: ReactNode; onClick: () => void }) {
  return <Button variant="ghost" w="100%" h="auto" p="9px 10px" gap="10px" borderRadius="8px" justifyContent="flex-start"
    fontSize="14px" bg={on ? 'bg.hover' : undefined} aria-current={on ? 'page' : undefined} onClick={onClick}>
    {icon}{label}{children}
  </Button>
}

const COUNT = { ml: 'auto', fontSize: '11.5px', fontWeight: 600, px: '7px', lineHeight: '20px', borderRadius: 'full', bg: 'bg.hover', color: 'fg.muted' } as const

export function AgentList({ agents, agentTriggers, selectedId, loading, connections, onConnections, triggerCount, triggerTotal, failed, triggers, onTriggers, onSelect, onNew, onHome, team, onTeam, own: runs, mineLink }: AgentListProps) {
  const startedBy = (id: number) => (agentTriggers ?? []).filter(t => t.agent_id === id || t.config.routes?.some(r => r.agent_id === id))
  const row = (agent: LocalAgent) => <AgentRailRow key={agent.id} agent={agent} triggers={startedBy(agent.id)} selected={selectedId === agent.id && !triggers && !connections} onSelect={onSelect} />
  const own = agents.filter(a => a.name !== 'General')
  const { Icon } = RUNS[runs]
  return <Flex direction="column" gap="4px" w={{ base: '100%', md: '280px' }} minH="0" flexShrink={0} p="16px 12px"
    borderRightWidth="1px" borderColor="border.default" bg="bg.canvas" layerStyle="ground">
    <Flex align="center" justify="space-between" gap="8px" mb="10px" flexShrink={0}>
      <Button variant="ghost" size="sm" px="4px" ml="-4px" gap="2px" fontSize="17px" fontWeight={600} aria-label="Back to all agents" onClick={onHome}>
        <ChevronLeft size={18} />Agents</Button>
      <Button size="sm" flexShrink={0} onClick={onNew}><Plus size={14} />New agent</Button>
    </Flex>
    {loading && <Text px="10px" color="fg.muted">Loading agents…</Text>}
    {team && team.kind !== 'none' && <Group title={RUNS.cloud.fact} icon={<RUNS.cloud.Icon size={13} aria-hidden />} state={team}>
      {team.kind === 'ready' && (team.rows.length ? team.rows.map(a => <TeamRailRow key={a.id} agent={a} onOpen={() => onTeam?.(a.id)} />)
        : <Text px="10px" fontSize="12.5px" color="fg.muted">{RUNS.cloud.empty}</Text>)}
    </Group>}
    <Flex direction="column" gap="4px" flex="1" minH="112px" overflowY="auto">
      <Group title={RUNS[runs].fact} icon={<Icon size={13} aria-hidden />}>
        {agents.filter(a => a.name === 'General').map(row)}
        {own.map(row)}
        {!loading && !own.length && <Text px="10px" fontSize="12.5px" color="fg.muted">{RUNS[runs].empty}</Text>}
      </Group>
      {mineLink && <Box mt="8px"><Group title={RUNS.computer.fact} icon={<RUNS.computer.Icon size={13} aria-hidden />}><MineLink path={mineLink} /></Group></Box>}
    </Flex>
    <Flex direction="column" gap="2px" mt="auto" pt="8px" borderTopWidth="1px" borderColor="border.default">
      <NavRow on={triggers} icon={<Zap size={16} />} label="Triggers" onClick={onTriggers}>
        {failed && <Box w="7px" h="7px" borderRadius="full" bg="danger.solid" role="img" aria-label="A trigger last failed" />}
        {triggerTotal !== null && <Box {...COUNT} {...(triggerTotal ? {} : { bg: 'transparent', fontWeight: 500 })}>{triggerTotal ? `${triggerCount} on` : 'none yet'}</Box>}
      </NavRow>
      <NavRow on={connections} icon={<Plug size={16} />} label="Connections" onClick={onConnections}>
        <Box {...COUNT} bg="transparent" fontWeight={500}>Slack</Box>
      </NavRow>
    </Flex>
  </Flex>
}
