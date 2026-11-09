import { useEffect, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Pin } from '@varic/ui/icons'
import type { LocalAgent, TurnStatus } from '../../../services/agentsLocalTypes'
import { RunsTag } from './runsWhere'
import type { Runs } from './runsWhere'

const MINUTE = 60_000

export function StatusDot({ status, done }: { status?: TurnStatus; done?: boolean }) {
  const working = status === 'running', queued = status === 'queued', failed = status === 'failed'
  return <Box aria-hidden w="8px" h="8px" flexShrink={0} borderRadius={failed ? '2px' : 'full'}
    bg={working ? 'accent.solid' : failed ? 'danger.solid' : done ? 'border.default' : undefined}
    borderWidth={working || failed || done ? 0 : '1.5px'} borderStyle={queued ? 'dashed' : 'solid'}
    borderColor={queued ? 'info.solid' : 'fg.subtle'} />
}

function railLabel(turn: LocalAgent['last_turn'], now: number): string {
  if (!turn) return 'idle'
  if (turn.status === 'running') {
    const mins = turn.started_at ? Math.max(0, Math.floor((now - new Date(turn.started_at).getTime()) / MINUTE)) : 0
    return mins ? `working · ${mins}m` : 'working'
  }
  if (turn.status === 'done' && turn.ended_at && now - new Date(turn.ended_at).getTime() < 12 * 60 * MINUTE)
    return `done · ${new Date(turn.ended_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
  return turn.status === 'queued' || turn.status === 'failed' ? turn.status : 'idle'
}

interface AgentRailRowProps { agent: LocalAgent; runs: Runs; selected: boolean; onSelect: (id: number) => void }

export function AgentRailRow({ agent, runs, selected, onSelect }: AgentRailRowProps) {
  const [now, setNow] = useState(Date.now())
  const status = agent.working ? 'running' : agent.last_turn?.status
  useEffect(() => {
    if (status !== 'running') return
    const timer = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [status])
  const general = agent.name === 'General'
  const label = agent.working > 1 ? `${agent.working} working` : railLabel(agent.last_turn, now)
  return <Button variant="ghost" h="auto" flexShrink={0} display="block" w="100%" p="9px 10px" borderRadius="8px" textAlign="left"
    fontWeight="normal" bg={selected ? 'bg.hover' : undefined} _hover={{ bg: selected ? 'bg.hover' : 'bg.subtle' }}
    aria-current={selected ? 'page' : undefined} onClick={() => onSelect(agent.id)}>
    <Flex align="center" gap="8px">
      <StatusDot status={status} />
      <Text truncate fontSize="14px" fontWeight={600}>{agent.name}</Text>
      <Flex ml="auto" align="center" gap="4px" flexShrink={0} fontSize="11.5px" fontWeight={500}
        color={status === 'failed' ? 'danger.solid' : status === 'queued' ? 'info.solid' : 'fg.subtle'}>
        {general && label === 'idle' ? <><Pin size={12} aria-hidden />Built in</> : label}
      </Flex>
    </Flex>
    <Flex align="center" gap="6px" pl="16px" mt="2px" minW="0">
      <RunsTag runs={runs} />
      <Text truncate fontSize="12.5px" color="fg.muted">{general ? 'Ask anything about this project' : agent.instructions.split('\n')[0] || 'No brief yet'}</Text>
    </Flex>
  </Button>
}
