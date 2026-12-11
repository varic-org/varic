import { onBox } from '../../../services/agentsLocalService'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Input, Menu, MenuContent, MenuItem, MenuTrigger, Text } from '@varic/ui'
import { AtSign, Clock, Eye, MessageSquare, MoreHorizontal, Plus, Search, Split, TriangleAlert, X, Plug, Sparkles } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentSession, LocalAgent } from '../../../services/agentsLocalTypes'
import { useTurnSettings } from './turnSettings'
import { ChatMenu, DeleteConfirm, RenameField, useChatEdit } from './ChatActions'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { extractError } from '../../../utils/apiError'
import { StatusDot } from './AgentRailRow'
import { AgentSetup } from './AgentSetup'
import type { Setup } from './AgentSetup'
import { TurnComposer } from './TurnComposer'
import { triggerLabel, triggerName } from './triggerPresentation'
import { pageHandle } from '../../../components/SlackConnect/useSlack'
import { proactiveLabel } from './proactiveSchedule'
import { SCHEDULED_CHECK, SourceChip, chatTitle, sourceLabel } from './threadParts'
import { fresh, peek } from './agentsCache'
import { MemoryView } from './MemoryView'
import { UsageView } from './UsageView'
import { RunsBadge, RunsDetail } from './runsWhere'

const DAY = 86400000
const KIND_ICON = { schedule: Clock, mention: AtSign, match: MessageSquare, router: Split, webhook: Plug, watch: Eye }
const CHIP = { size: 'sm', variant: 'outline', h: '24px', px: '9px', gap: '5px', borderRadius: '6px', bg: 'bg.subtle',
  fontSize: '12.5px', fontWeight: 500, _hover: { borderColor: 'accent.solid' } } as const
const GROUP = { px: '12px', pt: '14px', pb: '4px', fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const

const firstLine = (text: string) => text.replace(/[#*`>_]/g, '').split('\n').map(l => l.trim()).find(Boolean) ?? ''

function when(iso: string) {
  const d = new Date(iso), age = Date.now() - d.getTime()
  if (new Date().toDateString() === d.toDateString()) return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  if (age < 2 * DAY && new Date(Date.now() - DAY).toDateString() === d.toDateString()) return 'Yesterday'
  if (age < 7 * DAY) return d.toLocaleDateString([], { weekday: 'short' })
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' })
}
const group = (iso: string) => {
  const age = Date.now() - Date.parse(iso)
  return new Date().toDateString() === new Date(iso).toDateString() ? 'Today' : age < 7 * DAY ? 'This week' : 'Earlier'
}

function Marked({ text, q }: { text: string; q: string }) {
  if (!q) return <>{text}</>
  const parts = text.split(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'ig'))
  return <>{parts.map((p, i) => i % 2 ? <Box key={i} as="mark" bg="warning.subtle" color="inherit" borderRadius="3px" px="2px">{p}</Box> : p)}</>
}

function summary(c: AgentSession): { text: string; color?: string } {
  if (c.status === 'running') return { text: `Working · step ${c.steps + 1}`, color: 'accent.solid' }
  if (c.status === 'queued') return { text: 'Queued — waiting to start', color: 'info.solid' }
  if (c.status === 'failed') return { text: `Failed · ${firstLine(c.error || 'the task stopped')} — open to retry`, color: 'danger.solid' }
  if (c.status === 'cancelled') return { text: 'Stopped' }
  return { text: firstLine(c.answer) || 'No answer' }
}

interface AgentHomeProps {
  agent: LocalAgent
  draft?: string
  setup: Setup | null
  checked: string
  blocked: string
  triggers: AgentTrigger[] | null
  onTrigger: (id: number | 'new' | null) => void
  onOpen: (session: number) => void
  onStarted: (session: number) => void
  onDraftSent: () => void
  onEdit: () => void
  onCheck: () => void
  onDelete: () => void
  workspace: string
}

export function AgentHome({ agent, workspace, draft, setup, checked, blocked, triggers: loaded, onTrigger, onOpen, onStarted, onDraftSent, onEdit, onCheck, onDelete }: AgentHomeProps) {
  const triggers = loaded ?? []
  const turn = useTurnSettings(agent)
  const [chats, setChats] = useState(() => peek<AgentSession[]>(`chats:${agent.id}`) ?? null)
  const [query, setQuery] = useState('')
  const [tab, setTab] = useState<'chats' | 'memory' | 'usage'>('chats')
  const [error, setError] = useState('')
  const general = agent.name === 'General'
  const q = query.trim()
  const request = useRef(0)
  const load = useCallback(async () => {
    const version = ++request.current
    try {
      const rows = await (q ? service.sessions(agent.id, q) : fresh(`chats:${agent.id}`, () => service.sessions(agent.id)))
      if (version === request.current) { setChats(rows); setError('') }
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
  const openFolder = async () => {
    const r = await window.varic?.openFolder?.(agent.workdir).catch(() => null)
    if (r && !r.ok) setError(r.error || 'Could not open the folder.')
  }
  const send = async (message: string) => {
    const r = await service.startTurn(agent.id, message, undefined, turn.value)
    onStarted(r.session)
    onDraftSent()
    return ''
  }
  const folder = agent.workdir.split(/[\\/]/).filter(Boolean).pop()
  const empty = chats !== null && !chats.length && !q
  const composer = <TurnComposer agent={turn.agent} onUpdate={turn.update} blocked={blocked} disabled={chats === null} working={false}
    startsChat hero={empty} initialMessage={draft} onSend={send} />
  const rows: ReactNode[] = []
  let last = ''
  for (const c of chats ?? []) {
    const g = q ? '' : group(c.last_at)
    if (g !== last) { rows.push(<Text key={g} {...GROUP}>{g}</Text>); last = g }
    const s = summary(c)
    const name = chatTitle(c, agent, loaded)
    if (edit.renaming === c.session) { rows.push(<Flex key={c.session} px="12px" py="8px"><RenameField edit={edit} session={c.session} /></Flex>); continue }
    if (edit.deleting === c.session) { rows.push(<Box key={c.session} px="12px" py="6px"><DeleteConfirm edit={edit} session={c.session} /></Box>); continue }
    rows.push(<Flex key={c.session} align="center" role="group" aria-label={name} borderRadius="10px" _hover={{ bg: 'bg.subtle' }}>
      <Button variant="ghost" flex="1" minW="0" h="auto" display="grid" gridTemplateColumns="14px minmax(0, 1fr) 190px 64px 96px" gap="14px"
      alignItems="center" px="12px" py="10px" borderRadius="10px" textAlign="left" fontWeight="normal" _hover={{ bg: 'transparent' }} onClick={() => onOpen(c.session)}>
      <StatusDot status={c.status === 'done' || c.status === 'cancelled' ? undefined : c.status} done={c.status === 'done' || c.status === 'cancelled'} />
      <Flex direction="column" minW="0">
        <Text fontSize="14px" fontWeight={500} truncate><Marked text={name} q={q} /></Text>
        <Text fontSize="12.5px" truncate color={s.color ?? 'fg.muted'}><Marked text={q && c.match && c.match !== c.title ? firstLine(c.match) : s.text} q={q} /></Text>
      </Flex>
      <Box justifySelf="start" maxW="100%"><SourceChip>{sourceLabel(c.source, c.origin)}</SourceChip></Box>
      <Text fontSize="12px" color="fg.muted" textAlign="right">{c.turns} {c.turns === 1 ? 'turn' : 'turns'}</Text>
      <Text fontSize="12px" color="fg.muted" textAlign="right">{when(c.last_at)}</Text>
    </Button>
      <Flex opacity={0} _groupHover={{ opacity: 1 }} _focusWithin={{ opacity: 1 }} pr="4px">
        <ChatMenu running={c.status === 'running' || c.status === 'queued'} onRename={() => edit.rename(c.session, name)} onDelete={() => edit.askDelete(c.session)} />
      </Flex>
    </Flex>)
  }

  const tabs = <Flex gap="4px" role="tablist">{(['chats', 'memory', 'usage'] as const).map(k => <Button key={k} role="tab" aria-selected={tab === k}
    variant="ghost" size="sm" fontSize="15px" fontWeight={600} color={tab === k ? 'fg.default' : 'fg.muted'} onClick={() => setTab(k)}>
    {k === 'chats' ? <>Chats{!q && chats ? <Text as="span" fontSize="12.5px" color="fg.muted" fontWeight={400} ml="6px">{chats.length}</Text> : null}</> : k === 'memory' ? 'Memory' : 'Usage'}</Button>)}</Flex>
  return <Flex direction="column" h="100%" minH="0">
    <Flex align="flex-start" gap="16px" px="32px" pt="22px">
      <Flex direction="column" gap="3px" flex="1" minW="0">
        <Flex align="center" gap="12px" wrap="wrap"><Text as="h1" fontSize="24px" fontWeight={600} letterSpacing="-0.01em">{agent.name}</Text>
          <RunsBadge runs={onBox() ? 'cloud' : 'computer'} /></Flex>
        <RunsDetail runs={onBox() ? 'cloud' : 'computer'} workspace={workspace} workspaceId={agent.project_id === null ? agent.workspace_id ?? null : null} />
        <Text fontSize="13.5px" color="fg.muted" truncate>{general ? 'Ask anything about this project' : firstLine(agent.instructions) || 'No brief yet'}
          {folder && <> · <Text as="span" fontFamily="mono" fontSize="12px" title={agent.workdir}>{folder}</Text></>}</Text>
        {loaded && (!general || triggers.length) ? <Flex align="center" gap="6px" mt="8px" wrap="wrap">
          <Text fontSize="12.5px" color="fg.muted" mr="2px">{triggers.length || agent.proactive ? 'Started by' : 'No triggers yet — it only runs when you message it.'}</Text>
          {!!agent.proactive && <Button {...CHIP} onClick={onEdit} title="Runs on this schedule, read-only: does its job, or raises what it finds. Change it in Edit → Rules.">
            <Sparkles size={13} />{SCHEDULED_CHECK} · {proactiveLabel(agent.proactive, agent.proactive_tz)}</Button>}
          {triggers.map(t => { const Icon = KIND_ICON[t.kind]; return <Button key={t.id} {...CHIP} opacity={t.enabled ? 1 : 0.6}
            title={triggerName(t, pageHandle())} aria-label={`${triggerName(t, pageHandle())}${t.enabled ? '' : ', off'}`} onClick={() => onTrigger(t.id)}><Icon size={13} />{triggerLabel(t, pageHandle())}{t.enabled ? '' : ' · off'}</Button> })}
          <Button {...CHIP} borderStyle="dashed" bg="transparent" color="fg.muted" onClick={() => onTrigger('new')}><Plus size={13} />Add trigger</Button>
        </Flex> : null}
      </Flex>
      <Flex gap="2px" flexShrink={0}>
        {window.varic?.openFolder && folder && !onBox() && <Button variant="ghost" onClick={() => void openFolder()}>Open folder</Button>}
        <Button variant="ghost" onClick={onEdit}>Edit</Button>
        {!general && <Menu positioning={{ placement: 'bottom-end' }}>
          <MenuTrigger asChild><Button variant="ghost" aria-label="More"><MoreHorizontal size={16} /></Button></MenuTrigger>
          <MenuContent><MenuItem value="delete" tone="danger" disabled={agent.working > 0} onClick={onDelete}>Delete agent</MenuItem></MenuContent>
        </Menu>}
      </Flex>
    </Flex>
    {setup && <Box px="32px" pt="18px"><AgentSetup agent={agent} setup={setup} checked={checked} onEdit={onEdit} onCheck={onCheck} /></Box>}

    {tab === 'memory' ? <><Flex align="center" gap="4px" px="32px" pt="18px" pb="6px">{tabs}</Flex>
      <MemoryView agent={agent} onStarted={onStarted} /></>
    : tab === 'usage' ? <><Flex align="center" gap="4px" px="32px" pt="18px" pb="6px">{tabs}</Flex>
      <UsageView agent={agent} onOpen={onOpen} /></>
    : empty ? <><Flex align="center" gap="4px" px="32px" pt="18px" pb="6px">{tabs}</Flex>
      <Flex direction="column" justify="center" flex="1" px="32px" pb="40px">
      <Flex direction="column" gap="14px" maxW="680px" w="100%" mx="auto">
        <Box><Text fontSize="20px" fontWeight={600}>No chats yet</Text>
          <Text fontSize="14px" color="fg.muted" lineHeight="1.55">Write below to start the first one. Every chat you or a trigger starts will be listed here.</Text></Box>
        {composer}
      </Flex>
    </Flex></> : <>
      <Flex align="center" gap="12px" px="32px" pt="18px" pb="6px">
        {tabs}
        <Flex ml="auto" align="center" gap="8px" flex="1" maxW="360px" h="34px" px="11px" borderWidth="1px" borderRadius="8px"
          borderColor={q ? 'accent.solid' : 'border.default'} boxShadow={q ? '0 0 0 3px {colors.accent.solid/16}' : undefined} color="fg.muted">
          <Search size={15} /><Input border="0" bg="transparent" px="0" h="32px" aria-label="Search chats" placeholder="Search chats"
            value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => { if (e.key === 'Escape') setQuery('') }} />
          {q && <Button variant="ghost" size="sm" h="24px" minW="24px" p="0" aria-label="Clear search" onClick={() => setQuery('')}><X size={14} /></Button>}
        </Flex>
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
          borderRadius="10px" fontSize="13px" color="danger.solid"><TriangleAlert size={16} /><Text flex="1">{error}</Text>
          <Button size="sm" variant="outline" onClick={() => void load()}>Try again</Button></Flex>}
      </Box>
      <Box px="32px" pt="8px" pb="18px">{composer}</Box>
    </>}
  </Flex>
}
