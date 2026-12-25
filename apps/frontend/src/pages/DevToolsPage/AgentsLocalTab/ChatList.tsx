// An agent's Chats tab: its chats grouped by when, searchable, each renamed or deleted from its
// row, and the box that starts a new one.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Input, Text } from '@varic/ui'
import { Plus, Search, TriangleAlert, X } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentSession, LocalAgent } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { extractError } from '../../../utils/apiError'
import { HIDDEN, isHidden } from '../../../utils/connectionAccess'
import { useTurnSettings } from './turnSettings'
import { ChatMenu, DeleteConfirm, RenameField, useChatEdit } from './ChatActions'
import { StatusDot } from './AgentRailRow'
import { TurnComposer } from './TurnComposer'
import { SourceChip, chatTitle, sourceLabel } from './threadParts'
import { NEEDS_APPROVAL, firstLine, slackOrigin } from './runRows'
import { when } from './turnPresentation'
import { fresh, peek } from './agentsCache'
import { agentKey } from './agentScope'

const DAY = 86400000
const GROUP = { px: '12px', pt: '14px', pb: '4px', fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.muted' } as const

const group = (iso: string) => {
  const age = Date.now() - Date.parse(iso)
  return new Date().toDateString() === new Date(iso).toDateString() ? 'Today' : age < 7 * DAY ? 'This week' : 'Earlier'
}

function Marked({ text, q }: { text: string; q: string }) {
  if (!q) return <>{text}</>
  const parts = text.split(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'ig'))
  return <>{parts.map((p, i) => i % 2 ? <Box key={i} as="mark" bg="warning.subtle" color="inherit" borderRadius="3px" px="2px">{p}</Box> : p)}</>
}

/** A build that failed is a failed chat, whatever the agent's own turn ended as. */
const lost = (c: AgentSession) => !!c.build_failed && c.status === 'done'

function summary(c: AgentSession): { text: string; color?: string } {
  if (c.waiting) return { text: NEEDS_APPROVAL, color: 'fg.default' }
  if (c.status === 'running') return { text: 'Working', color: 'accent.solid' }
  if (c.status === 'queued') return { text: 'Queued, waiting to start', color: 'fg.default' }
  if (isHidden(c) && c.status !== 'cancelled') {
    return c.status === 'failed' ? { text: HIDDEN.chatFailed, color: 'danger.solid' } : { text: HIDDEN.chatDone(c.hidden_by!) }
  }
  if (c.status === 'failed') return { text: `Failed · ${firstLine(c.error || 'the task stopped')} — open to retry`, color: 'danger.solid' }
  if (c.status === 'cancelled') return { text: 'Stopped' }
  if (lost(c)) return { text: c.build_failed!, color: 'danger.solid' }
  return { text: firstLine(c.answer) || 'No answer' }
}

/** A chat someone had with it: started from the app or the CLI, a Slack thread, a run someone
 *  replied to, or one that has a name. A trigger's one-off run is not a chat; it lists in Activity. */
export const isChat = (c: Pick<AgentSession, 'source' | 'origin' | 'turns' | 'renamed'>) =>
  c.source !== 'trigger' || c.turns > 1 || !!c.renamed || !!slackOrigin(c.origin)

interface ChatListProps {
  agent: LocalAgent
  triggers: AgentTrigger[] | null
  blocked: string
  onOpen: (session: number) => void
  onStarted: (session: number) => void
  /** The chats' count, for the tab's label. */
  onCount: (n: number) => void
}

export function ChatList({ agent, triggers, blocked, onOpen, onStarted, onCount }: ChatListProps) {
  const turn = useTurnSettings(agent)
  const [chats, setChats] = useState(() => peek<AgentSession[]>(agentKey('chats', agent))?.filter(isChat) ?? null)
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const q = query.trim()
  const request = useRef(0)
  const load = useCallback(async () => {
    const version = ++request.current
    try {
      const rows = await (q ? service.sessions(agent.id, q) : fresh(agentKey('chats', agent), () => service.sessions(agent.id)))
      const mine = rows.filter(isChat)
      if (version === request.current) { setChats(mine); setError(''); if (!q) onCount(mine.length) }
    } catch (e) { if (version === request.current) setError(extractError(e, 'Could not read the chats.')) }
  }, [agent.id, q])
  const edit = useChatEdit(agent.id, () => void load())
  useEffect(() => {
    const timer = window.setTimeout(() => void load(), q ? 250 : 0)
    return () => { window.clearTimeout(timer); request.current++ }
  }, [load, q])
  const busy = chats?.some(c => c.status === 'running' || c.status === 'queued')
  useEffect(() => {
    const timer = window.setInterval(() => void load(), busy ? 2000 : 6000)
    return () => window.clearInterval(timer)
  }, [busy, load])
  const send = async (message: string) => {
    const r = await service.startTurn(agent.id, message, undefined, turn.value)
    onStarted(r.session)
    return ''
  }
  const empty = chats !== null && !chats.length && !q
  const composer = <TurnComposer agent={turn.agent} onUpdate={turn.update} blocked={blocked} disabled={chats === null} working={false}
    startsChat hero={empty} onSend={send} />
  if (empty) return <Flex direction="column" justify="center" flex="1" px="32px" pb="40px">
    <Flex direction="column" gap="14px" maxW="680px" w="100%" mx="auto">
      <Box><Text fontSize="20px" fontWeight={600}>No chats yet</Text>
        <Text fontSize="14px" color="fg.muted" lineHeight="1.55">Write below to start the first one. Every chat you or a trigger starts will be listed here.</Text></Box>
      {composer}
    </Flex>
  </Flex>

  const rows: ReactNode[] = []
  let last = ''
  for (const c of chats ?? []) {
    const g = q ? '' : group(c.last_at)
    if (g !== last) { rows.push(<Text key={g} as="h3" {...GROUP}>{g}</Text>); last = g }
    const s = summary(c)
    const name = chatTitle(c, agent, triggers)
    if (edit.renaming === c.session) { rows.push(<Flex key={c.session} px="12px" py="8px"><RenameField edit={edit} session={c.session} /></Flex>); continue }
    if (edit.deleting === c.session) { rows.push(<Box key={c.session} px="12px" py="6px"><DeleteConfirm edit={edit} session={c.session} /></Box>); continue }
    rows.push(<Flex key={c.session} align="center" role="group" aria-label={name} borderRadius="10px" borderWidth="1px" borderColor="transparent" _hover={{ borderColor: 'border.default' }}>
      <Button variant="ghost" flex="1" minW="0" h="auto" display="grid" gridTemplateColumns="14px minmax(0, 1fr) auto" gap="14px"
        alignItems="center" px="12px" py="10px" borderRadius="10px" textAlign="left" fontWeight="normal" _hover={{ bg: 'transparent' }} onClick={() => onOpen(c.session)}>
        <StatusDot status={lost(c) ? 'failed' : c.status === 'done' || c.status === 'cancelled' ? undefined : c.status} done={c.status === 'done' && !lost(c)} waiting={c.waiting} />
        <Flex direction="column" minW="0">
          <Text fontSize="14px" fontWeight={500} truncate><Marked text={name} q={q} /></Text>
          <Text fontSize="12.5px" truncate color={s.color ?? 'fg.muted'}>{isHidden(c) ? s.text : <Marked text={q && c.match && c.match !== c.title ? c.match : s.text} q={q} />}</Text>
        </Flex>
        <Flex align="center" gap="12px" fontSize="12px" color="fg.muted">
          <SourceChip>{sourceLabel(c.source, c.origin, c.by)}</SourceChip>
          <Text minW="52px" textAlign="right">{c.turns} {c.turns === 1 ? 'turn' : 'turns'}</Text>
          <Text minW="64px" textAlign="right">{when(c.last_at)}</Text>
        </Flex>
      </Button>
      <Flex opacity={0} _groupHover={{ opacity: 1 }} _focusWithin={{ opacity: 1 }} pr="4px">
        <ChatMenu running={c.status === 'running' || c.status === 'queued'} onRename={() => edit.rename(c.session, name)} onDelete={() => edit.askDelete(c.session)} />
      </Flex>
    </Flex>)
  }
  return <Flex direction="column" flex="1" minH="0">
    <Flex align="center" gap="12px" mx="32px" mt="16px" mb="4px">
      <Flex align="center" gap="8px" flex="1" maxW="320px" h="32px" px="10px" borderWidth="1px" borderRadius="6px" bg="bg.surface"
        borderColor={q ? 'accent.solid' : 'border.default'} boxShadow={q ? 'focus' : undefined} color="fg.muted">
        <Search size={15} /><Input border="0" bg="transparent" px="0" h="30px" aria-label="Search chats" placeholder="Search chats"
          value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => { if (e.key === 'Escape') setQuery('') }} />
        {q && <Button variant="ghost" size="sm" h="24px" minW="24px" p="0" aria-label="Clear search" onClick={() => setQuery('')}><X size={14} /></Button>}
      </Flex>
      <Button ml="auto" variant="outline" onClick={() => { setQuery(''); document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Start a new chat"]')?.focus() }}>
        <Plus size={14} />New chat</Button>
    </Flex>
    <Box flex="1" minH="0" overflowY="auto" px="20px">
      {chats === null && !error && <Text px="12px" py="10px" color="fg.muted">Loading chats…</Text>}
      {q && chats && chats.length > 0 && <Text {...GROUP}>{chats.length} {chats.length === 1 ? 'chat mentions' : 'chats mention'} “{q}”</Text>}
      {edit.error && <Text px="12px" role="alert" fontSize="13px" color="danger.solid">{edit.error}</Text>}
      {rows}
      {q && chats && !chats.length && <Flex direction="column" gap="6px" m="28px 12px 0">
        <Text fontSize="15px" fontWeight={600}>No chats mention “{q}”</Text>
        <Text fontSize="13.5px" color="fg.muted">Try fewer words, or start a new chat about it below.</Text>
        <Button mt="4px" alignSelf="flex-start" variant="outline" onClick={() => setQuery('')}>Clear search</Button>
      </Flex>}
      {error && <Flex role="alert" align="center" gap="10px" m="10px 12px 0" p="12px 14px" borderWidth="1px" borderColor="danger.solid/30" bg="danger.subtle"
        borderRadius="10px" fontSize="13px"><Box color="danger.solid"><TriangleAlert size={16} /></Box><Text flex="1" color="fg.default">{error}</Text>
        <Button size="sm" variant="outline" onClick={() => void load()}>Try again</Button></Flex>}
    </Box>
    <Box px="32px" pt="8px" pb="18px">{composer}</Box>
  </Flex>
}
