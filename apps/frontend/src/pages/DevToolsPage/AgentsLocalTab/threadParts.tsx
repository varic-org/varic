import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { AtSign, Check, Clock, Square, Terminal, X, Zap } from '@varic/ui/icons'
import type { AgentSession, AgentTurn, LocalAgent } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { proactiveLabel } from './proactiveSchedule'
import { triggerLabel } from './triggerPresentation'
import { pageHandle } from '../../../components/SlackConnect/useSlack'
import { slackOrigin } from './runRows'

export const clock = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : ''

export function Spinner() {
  return <Box aria-hidden w="12px" h="12px" flexShrink={0} borderRadius="full" borderWidth="2px"
    borderColor="border.default" borderTopColor="accent.solid" animation="spin 0.8s linear infinite"
    css={{ '@media (prefers-reduced-motion: reduce)': { animation: 'none' } }} />
}

// The text is fg.default on every tone (a tone's solid on its own subtle is under 4.5:1 in some
// palettes); the icon and the border carry the tone.
const TONES = {
  done: { bg: 'accent.subtle', icon: 'accent.solid', borderColor: 'accent.solid/30' },
  working: { bg: 'bg.canvas', icon: 'accent.solid', borderColor: 'accent.solid/30' },
  waiting: { bg: 'warning.subtle', icon: 'warning.solid', borderColor: 'warning.solid/40' },
  queued: { bg: 'info.subtle', icon: 'info.solid', borderColor: 'info.solid/40' },
  failed: { bg: 'danger.subtle', icon: 'danger.solid', borderColor: 'danger.solid/30' },
  stopped: { bg: 'bg.hover', icon: 'fg.muted', borderColor: 'border.default' },
} as const

export function StatusChip({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  const { icon: color, ...look } = TONES[tone]
  const icon = tone === 'done' ? <Check size={13} /> : tone === 'working' ? <Spinner />
    : tone === 'queued' || tone === 'waiting' ? <Clock size={13} /> : <X size={13} />
  return <Flex as="span" align="center" gap="6px" h="22px" px="9px" borderRadius="full" borderWidth="1px"
    fontSize="12px" fontWeight={600} flexShrink={0} color="fg.default" {...look}><Flex as="span" color={color}>{icon}</Flex>{children}</Flex>
}

/** Stop for a run: Stopping… from the click until the run ends; `stopping` is the server saying a stop is on its way.
 *  `composer`: sized to sit beside Send. */
export function StopButton({ stopping, onStop, composer }: { stopping?: boolean; onStop: () => Promise<unknown> | void; composer?: boolean }) {
  const [asked, setAsked] = useState(false)
  const busy = asked || !!stopping
  const stop = async () => { setAsked(true); try { await onStop() } finally { setAsked(false) } }
  return <>
    <Button size="sm" variant="outline" loading={busy} loadingText="Stopping…" disabled={busy} onClick={() => void stop()}
      aria-label="Stop the AI" title="Stop the AI" {...(composer ? { h: '34px', px: '12px', borderRadius: '10px', flexShrink: 0 } : {})}><Square size={12} />Stop</Button>
    <Text srOnly role="status">{busy ? 'Stopping' : ''}</Text>
  </>
}

export function SourceChip({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return <Flex as="span" align="center" gap="4px" h="20px" px="7px" borderRadius="5px" bg="bg.hover" borderWidth="1px" maxW="100%"
    borderColor="border.default" color="fg.default" fontFamily="mono" fontSize="11px" whiteSpace="nowrap" overflow="hidden">{icon}{children}</Flex>
}

export { slackOrigin }

export const SCHEDULED_CHECK = 'Scheduled check'

/** A chat's name: what someone renamed it to, else what started it (a schedule or trigger), then its first message. */
export function chatTitle(c: Pick<AgentSession, 'title' | 'renamed' | 'source' | 'origin' | 'trigger_id'>,
  agent: Pick<LocalAgent, 'proactive' | 'proactive_tz'>, triggers: AgentTrigger[] | null): string {
  if (c.renamed) return c.title
  if (c.origin === 'proactive') return agent.proactive ? `${SCHEDULED_CHECK} · ${proactiveLabel(agent.proactive, agent.proactive_tz)}` : SCHEDULED_CHECK
  const t = c.source === 'trigger' && !slackOrigin(c.origin) ? triggers?.find(x => x.id === c.trigger_id) : undefined
  return t ? `${triggerLabel(t, pageHandle())} · ${c.title}` : c.title
}

/** Who started a run nobody typed: "your scheduled check", the trigger by its condition, the person
 *  who started it elsewhere, else "a trigger". */
export function startedBy(turn: Pick<AgentTurn, 'origin' | 'trigger_id' | 'by'>, triggers: AgentTrigger[] | null): string {
  if (turn.origin === 'proactive') return 'your scheduled check'
  const t = triggers?.find(x => x.id === turn.trigger_id)
  if (turn.by && !t) return turn.origin ? `${turn.by} · ${turn.origin}` : turn.by
  return t ? `your trigger "${triggerLabel(t, pageHandle())}"` : 'a trigger'
}

/** `by`: the person who started it from outside the app, by no trigger of the agent's. */
export function sourceLabel(source: AgentTurn['source'], origin: string, by = '') {
  const slack = slackOrigin(origin)
  if (origin === 'proactive') return 'Suggestion'
  if (source === 'trigger' && by && !slack) return origin ? `${by} · ${origin}` : by
  return source === 'ui' ? 'You' : source === 'cli' ? 'CLI' : slack ? `Slack · ${slack.channel}` : `Trigger · ${origin || 'schedule'}`
}

export function TurnSource({ turn, onTrigger }: { turn: AgentTurn; onTrigger?: (id: number) => void }) {
  const slack = slackOrigin(turn.origin)
  const time = clock(turn.started_at)
  const meta = turn.source === 'ui' ? ['You', time]
    : turn.source === 'cli' ? ['varic agent send', time]
      : slack ? [slack.who, time] : [turn.origin === 'proactive' ? SCHEDULED_CHECK : turn.origin || 'Scheduled run', time]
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

export function Bubble({ text }: { text: string }) {
  return <Box bg="accent.subtle" px="14px" py="9px" borderRadius="12px" fontSize="14px">
    <Text whiteSpace="pre-wrap" overflowWrap="anywhere">{text}</Text>
  </Box>
}

/** One bubble per message the turn answers: several when they waited together. */
export function UserMessage({ turn, onTrigger }: { turn: AgentTurn; onTrigger?: (id: number) => void }) {
  return <Flex direction="column" align="flex-end" gap="5px" alignSelf="flex-end" maxW="72%">
    <TurnSource turn={turn} onTrigger={onTrigger} />
    {turn.origin === 'proactive' ? <Text fontSize="12.5px" color="fg.muted" textAlign="right">Ran on its schedule: did its job, or looked for something worth raising. Read-only.</Text>
      : turn.messages?.length ? turn.messages.map(m => <Bubble key={m.id} text={m.text} />) : <Bubble text={turn.prompt} />}
  </Flex>
}

export function Reply({ failed, children }: { failed?: boolean; children: ReactNode }) {
  return <Flex direction="column" gap="8px" pl="16px" py="2px" borderLeftWidth="2px"
    borderColor={failed ? 'danger.solid/40' : 'border.default'}>{children}</Flex>
}
