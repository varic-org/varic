import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { AtSign, Check, Clock, Terminal, X, Zap } from '@varic/ui/icons'
import type { AgentTurn } from '../../../services/agentsLocalTypes'

export const clock = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : ''

export function Spinner() {
  return <Box aria-hidden w="12px" h="12px" flexShrink={0} borderRadius="full" borderWidth="2px"
    borderColor="border.default" borderTopColor="accent.solid" animation="spin 0.8s linear infinite"
    css={{ '@media (prefers-reduced-motion: reduce)': { animation: 'none' } }} />
}

const TONES = {
  done: { bg: 'accent.subtle', color: 'accent.solid', borderColor: 'accent.solid/30' },
  working: { bg: 'bg.canvas', color: 'accent.solid', borderColor: 'accent.solid/30' },
  queued: { bg: 'info.subtle', color: 'info.solid', borderColor: 'info.solid/40' },
  failed: { bg: 'danger.subtle', color: 'danger.solid', borderColor: 'danger.solid/30' },
} as const

export function StatusChip({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  const icon = tone === 'done' ? <Check size={13} /> : tone === 'working' ? <Spinner />
    : tone === 'queued' ? <Clock size={13} /> : <X size={13} />
  return <Flex as="span" align="center" gap="6px" h="22px" px="9px" borderRadius="full" borderWidth="1px"
    fontSize="12px" fontWeight={600} flexShrink={0} {...TONES[tone]}>{icon}{children}</Flex>
}

export function SourceChip({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return <Flex as="span" align="center" gap="4px" h="20px" px="7px" borderRadius="5px" bg="bg.hover" borderWidth="1px" maxW="100%"
    borderColor="border.default" color="fg.default" fontFamily="mono" fontSize="11px" whiteSpace="nowrap" overflow="hidden">{icon}{children}</Flex>
}

export function slackOrigin(origin: string) {
  const m = origin.match(/^Slack\s+(#[^·]+)(?:\s*·\s*(.*))?$/)
  return m ? { channel: m[1].trim(), who: m[2] ?? '' } : null
}

export function sourceLabel(source: AgentTurn['source'], origin: string) {
  const slack = slackOrigin(origin)
  if (origin === 'proactive') return 'Suggestion'
  return source === 'ui' ? 'You' : source === 'cli' ? 'CLI' : slack ? `Slack · ${slack.channel}` : `Trigger · ${origin || 'schedule'}`
}

export function TurnSource({ turn, onTrigger }: { turn: AgentTurn; onTrigger?: (id: number) => void }) {
  const slack = slackOrigin(turn.origin)
  const time = clock(turn.started_at)
  const meta = turn.source === 'ui' ? ['You', time]
    : turn.source === 'cli' ? ['varic agent send', time]
      : slack ? [slack.who, time] : [turn.origin || 'Scheduled run', time]
  return <Flex as="span" align="center" gap="6px" fontSize="11.5px" fontWeight={500} color="fg.muted">
    {turn.source === 'cli' && <SourceChip icon={<Terminal size={11} />}>CLI</SourceChip>}
    {turn.source === 'trigger' && (slack
      ? <SourceChip icon={<AtSign size={11} />}>Slack</SourceChip>
      : <SourceChip icon={<Zap size={11} />}>Trigger</SourceChip>)}
    {meta.filter(Boolean).join(' · ')}
    {turn.source === 'trigger' && turn.trigger_id != null && onTrigger && <>{' · '}
      <Button variant="link" size="sm" fontSize="11.5px" color="accent.solid" onClick={() => onTrigger(turn.trigger_id!)}>Edit trigger</Button></>}
  </Flex>
}

export function UserMessage({ turn, onTrigger }: { turn: AgentTurn; onTrigger?: (id: number) => void }) {
  return <Flex direction="column" align="flex-end" gap="5px" alignSelf="flex-end" maxW="72%">
    <TurnSource turn={turn} onTrigger={onTrigger} />
    <Box bg="accent.subtle" px="14px" py="9px" borderRadius="12px" fontSize="14px">
      <Text whiteSpace="pre-wrap" overflowWrap="anywhere">{turn.prompt}</Text>
    </Box>
  </Flex>
}

export function Reply({ failed, children }: { failed?: boolean; children: ReactNode }) {
  return <Flex direction="column" gap="8px" pl="16px" py="2px" borderLeftWidth="2px"
    borderColor={failed ? 'danger.solid/40' : 'border.default'}>{children}</Flex>
}
