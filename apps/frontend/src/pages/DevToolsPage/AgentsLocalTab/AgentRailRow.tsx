import { useEffect, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Pin } from '@varic/ui/icons'
import type { ReactNode } from 'react'
import type { LocalAgent, TurnStatus } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { pageHandle } from '../../../components/SlackConnect/useSlack'
import { triggerLabel } from './triggerPresentation'
import { proactiveLabel } from './proactiveSchedule'
import { SCHEDULED_CHECK } from './threadParts'
import { outcomeLine } from './homeRows'
import { NEEDS_APPROVAL } from './runRows'
import type { TeamAgent } from './AgentList'

const MINUTE = 60_000

export function StatusDot({ status, done, waiting }: { status?: TurnStatus; done?: boolean; waiting?: boolean }) {
  const working = status === 'running', queued = status === 'queued', failed = status === 'failed'
  return <Box aria-hidden w="8px" h="8px" flexShrink={0} borderRadius={failed ? '2px' : 'full'}
    bg={waiting ? 'warning.solid' : working ? 'accent.solid' : failed ? 'danger.solid' : done ? 'success.solid' : undefined}
    borderWidth={working || failed || done ? 0 : '1.5px'} borderStyle={queued ? 'dashed' : 'solid'}
    borderColor={queued ? 'info.solid' : 'fg.subtle'} />
}

function railLabel(turn: LocalAgent['last_turn'], now: number): string {
  if (!turn) return 'Idle'
  if (turn.status === 'running') {
    const mins = turn.started_at ? Math.max(0, Math.floor((now - new Date(turn.started_at).getTime()) / MINUTE)) : 0
    return mins ? `Working · ${mins}m` : 'Working'
  }
  if (turn.status === 'done' && turn.ended_at && now - new Date(turn.ended_at).getTime() < 12 * 60 * MINUTE)
    return `Done · ${new Date(turn.ended_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
  return turn.status === 'queued' ? 'Queued' : turn.status === 'failed' ? 'Failed' : 'Idle'
}

/** What starts it, in a line: its first trigger (and how many more), else only you. */
export function startsWhen(agent: Pick<LocalAgent, 'name' | 'proactive' | 'proactive_tz'>, triggers: AgentTrigger[], bot = 'varic'): string {
  const first = triggers[0]
  if (first) return `${triggerLabel(first, bot)}${first.enabled ? '' : ' · paused'}${triggers.length > 1 ? ` · +${triggers.length - 1}` : ''}`
  if (agent.proactive) return `${SCHEDULED_CHECK} · ${proactiveLabel(agent.proactive, agent.proactive_tz)}`
  return agent.name === 'General' ? 'Answers anything · only when you message it' : 'Only when you message it'
}

interface AgentRailRowProps { agent: LocalAgent; triggers: AgentTrigger[]; selected: boolean; onSelect: (id: number) => void }

type Lived = Pick<LocalAgent, 'name' | 'working' | 'waiting' | 'last_turn'>

/** One rail row: its dot, name and state, and a line under them. */
function RailRow({ agent, selected, line, onClick }: { agent: Lived; selected: boolean; line: string; onClick: () => void }) {
  const [now, setNow] = useState(Date.now())
  const status = agent.working ? 'running' : agent.last_turn?.status
  useEffect(() => {
    if (status !== 'running') return
    const timer = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [status])
  const label = agent.waiting ? NEEDS_APPROVAL : agent.working > 1 ? `${agent.working} working` : railLabel(agent.last_turn, now)
  const state: ReactNode = agent.name === 'General' && label === 'Idle' ? <><Pin size={12} aria-hidden />Built in</> : label
  return <Button variant="ghost" h="auto" flexShrink={0} display="block" w="100%" p="9px 10px" borderRadius="8px" textAlign="left"
    fontWeight="normal" bg={selected ? 'bg.hover' : undefined} _hover={{ bg: selected ? 'bg.hover' : 'bg.subtle' }}
    aria-current={selected ? 'page' : undefined} onClick={onClick}>
    <Flex align="center" gap="8px">
      <StatusDot status={status} waiting={!!agent.waiting} />
      <Text truncate fontSize="14px" fontWeight={600}>{agent.name}</Text>
      <Flex ml="auto" align="center" gap="4px" flexShrink={0} fontSize="11.5px" fontWeight={500}
        color={status === 'failed' ? 'danger.solid' : selected || status === 'queued' ? 'fg.default' : 'fg.muted'}>{state}</Flex>
    </Flex>
    <Text truncate pl="16px" mt="2px" fontSize="12.5px" color={selected ? 'fg.default' : 'fg.muted'}>{line}</Text>
  </Button>
}

export function AgentRailRow({ agent, triggers, selected, onSelect }: AgentRailRowProps) {
  return <RailRow agent={agent} selected={selected} line={startsWhen(agent, triggers, pageHandle())} onClick={() => onSelect(agent.id)} />
}

/** A team agent on the app's rail (read through the shell): its state and how its last run went;
 *  it opens on the Varic server. */
export function TeamRailRow({ agent, onOpen }: { agent: TeamAgent; onOpen: () => void }) {
  const lived = { name: agent.name, working: agent.working ?? 0, waiting: agent.waiting, last_turn: agent.last_turn ?? null }
  return <RailRow agent={lived} selected={false} line={outcomeLine(lived)} onClick={onOpen} />
}
