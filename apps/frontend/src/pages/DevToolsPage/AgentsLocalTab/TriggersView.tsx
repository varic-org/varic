import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, SegmentedControl, Switch, Text } from '@varic/ui'
import { Check, ChevronDown, ChevronLeft, CircleHelp, Pause, Plus, X } from '@varic/ui/icons'
import type { LocalAgent } from '../../../services/agentsLocalTypes'
import type { AgentTrigger, TriggerFire } from '../../../services/agentsTriggerTypes'
import { cardKind, type CardKind } from './triggerConfig'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import { extractError } from '../../../utils/apiError'
import { CLASH_RULE, clashes, githubLabel, handleFor, latestFailures, placeLabel, scheduleLabel, slackManner, stamp, triggerName } from './triggerPresentation'
import { pageHandle } from '../../../components/SlackConnect/useSlack'
import { isTeamsChannel } from '../../../components/TeamsConnect/model'
import { Spinner } from './threadParts'
import { TriggerCard } from './Inspector/TriggerCard'
import { KIND_ICON, KindMenu } from './Inspector/triggerKinds'

interface TriggersViewProps { agents: LocalAgent[]; initialId: number | 'new' | null; contextAgent: LocalAgent | null
  /** Where Back goes when no agent opened this page: the agent page last shown, else the list. */
  backTo?: string; onBack: () => void; onChanged: () => void; onRun: (agentId: number, turnId: number) => void; onConnections: () => void }

const WEEK = 7 * 24 * 60 * 60 * 1000

export function AgentChip({ children }: { children: ReactNode }) {
  return <Box as="span" display="inline-block" px="7px" mx="2px" lineHeight="22px" borderRadius="5px" bg="bg.hover" fontSize="13px" fontWeight={600}>{children}</Box>
}
export function PlaceChip({ children }: { children: ReactNode }) {
  return <Box as="span" display="inline-block" px="7px" mx="2px" lineHeight="20px" borderRadius="5px" bg="bg.hover" borderWidth="1px"
    borderColor="border.default" fontFamily="mono" fontSize="11.5px">{children}</Box>
}

const B = ({ children }: { children: ReactNode }) => <Text as="span" fontWeight={600}>{children}</Text>

function sentence(t: AgentTrigger, teamsBot: string): ReactNode {
  const c = t.config, agent = <AgentChip>{t.agent_name}</AgentChip>
  if (t.kind === 'schedule') return <><B>{scheduleLabel(c)}</B>{c.check && <>, when <B>{c.check.github ? `GitHub ${c.check.github}` : c.check.url}</B> changes</>}, run {agent} with “{c.prompt}”</>
  if (t.kind === 'mention') return <>When <B>@{handleFor(c, pageHandle(), teamsBot)}</B> is mentioned in <PlaceChip>{placeLabel(c)}</PlaceChip>, run {agent} and reply in the thread.</>
  if (t.kind === 'match') return <>When a message in <PlaceChip>{placeLabel(c)}</PlaceChip> contains {c.words?.map((w, i) =>
    <Fragment key={w}>{i ? ' or ' : ''}<B>“{w}”</B></Fragment>)}, run {agent}. No @ needed.{slackManner(t) && ` ${slackManner(t)}.`}</>
  if (t.kind === 'watch') return <>Watching <PlaceChip>{placeLabel(c)}</PlaceChip> with {agent} for “{c.prompt}”{c.only_words && c.words?.length
    ? <> (messages with {c.words.map((w, i) => <Fragment key={w}>{i ? ' or ' : ''}<B>“{w}”</B></Fragment>)})</> : ''}. {slackManner(t) || 'It replies when one needs attention'}.</>
  if (t.kind === 'webhook' && c.github) return <>When <PlaceChip>{githubLabel(c.github)}</PlaceChip>, run {agent}.</>
  if (t.kind === 'webhook') {
    const line = c.prompt?.trim().split('\n')[0] ?? ''
    return <>When its <B>webhook URL</B> is called, run {agent} with {line ? `“${line.length > 80 ? `${line.slice(0, 80)}…` : line}”` : 'the prompt filled from the body'}.</>
  }
  return <><B>@varic router</B> sorts mentions by what they’re asking and hands each to the agent whose route fits.</>
}

function FireIcon({ status }: { status: string }) {
  if (status === 'running' || status === 'queued') return <Spinner />
  if (status === 'failed') return <Box color="danger.solid"><X size={13} /></Box>
  if (status === 'asked') return <Box color="info.solid"><CircleHelp size={13} /></Box>
  return <Box color="accent.solid"><Check size={13} /></Box>
}

/** The Teams bot's name, asked for only once a trigger listens in Teams. */
function useTeamsBot(triggers: AgentTrigger[], agents: LocalAgent[], fallback: string) {
  const owner = agents.find(a => triggers.some(t => t.agent_id === a.id && isTeamsChannel(t.config.channel_id)))
  const project = owner?.project_id ?? null, workspace = owner?.workspace_id ?? null
  const [name, setName] = useState('')
  useEffect(() => {
    if (!project && !workspace) return
    service.teams(project ? { project_id: project } : { workspace_id: workspace! }).then(c => setName(c.bot_name || ''), () => setName(''))
  }, [project, workspace])
  return name || fallback
}

export function TriggersView({ agents, initialId, onRun, contextAgent, backTo = 'agents', onBack, onChanged, onConnections }: TriggersViewProps) {
  const [filter, setFilter] = useState<'agent' | 'all' | 'failed'>(contextAgent ? 'agent' : 'all')
  const [triggers, setTriggers] = useState<AgentTrigger[]>([])
  const [fires, setFires] = useState<TriggerFire[]>([])
  const [edit, setEdit] = useState<number | 'new' | null>(initialId)
  const [newKind, setNewKind] = useState<CardKind>('schedule')
  // The card opens above the list; closed, focus goes back to the row or button that opened it.
  const opener = useRef<HTMLElement | null>(null)
  const newButton = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (edit === null && opener.current) { opener.current.focus(); opener.current = null } }, [edit])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const agentIds = agents.map(a => a.id).join(',')
  const workspaceId = agents[0]?.workspace_id
  const latest = useRef(0)
  const [everyTrigger, setEveryTrigger] = useState<AgentTrigger[]>([])
  const load = useCallback(async () => {
    const mine = new Set(agentIds.split(',').map(Number))
    const call = ++latest.current
    try {
      const [ts, fs] = await Promise.all([service.list(workspaceId), service.fires(workspaceId)])
      if (call !== latest.current) return
      setTriggers(ts.filter(t => mine.has(t.agent_id))); setEveryTrigger(ts); setFires(fs.filter(f => mine.has(f.agent_id))); setError('')
    } catch (e) { if (call === latest.current) setError(extractError(e, 'Could not load triggers.')) }
    finally { if (call === latest.current) setLoading(false) }
  }, [agentIds, workspaceId])
  useEffect(() => { void load(); const timer = window.setInterval(() => void load(), 10000); return () => window.clearInterval(timer) }, [load])
  useEffect(() => { setEdit(initialId) }, [initialId])
  useEffect(() => { setFilter(contextAgent ? 'agent' : 'all') }, [contextAgent])
  const setOn = (t: AgentTrigger, enabled: boolean) => service.update(t.id, { enabled })
    .then(() => setTriggers(ts => ts.map(x => x.id === t.id ? { ...x, enabled } : x)))
  const change = async (work: Promise<unknown>, failure: string) => {
    setBusy(true)
    try { await work; await load(); onChanged() }
    catch (e) { setError(extractError(e, failure)) }
    finally { setBusy(false) }
  }
  const failed = latestFailures(fires)
  const forAgent = triggers.filter(t => t.agent_id === contextAgent?.id || t.config.routes?.some(r => r.agent_id === contextAgent?.id))
  const visible = filter === 'agent' ? forAgent : filter === 'failed' ? triggers.filter(t => failed.has(t.id)) : triggers
  const running = visible.filter(t => t.enabled)
  const shownFires = filter === 'agent' ? fires.filter(f => f.agent_id === contextAgent?.id) : fires
  const selected = triggers.find(t => t.id === edit)
  const bot = pageHandle()
  const teamsBot = useTeamsBot(triggers, agents, bot)
  const close = () => { setEdit(null); void load() }
  const card = (edit === 'new' || selected) && <Box maxW="720px"><TriggerCard key={edit === 'new' ? `new-${newKind}` : edit} agentId={contextAgent?.id ?? agents[0]?.id ?? 0}
    agents={agents} bot={bot} kind={edit === 'new' ? newKind : undefined} trigger={selected} onRun={onRun} onConnections={onConnections}
    onClose={close} onChanged={() => { void load(); onChanged() }}
    onDeleted={id => { setTriggers(ts => ts.filter(t => t.id !== id)); opener.current = newButton.current; close(); onChanged() }} /></Box>
  const newTrigger = (more: object) => <KindMenu bot={bot} check={false} onPick={k => { if (k === 'check') return; opener.current = newButton.current; setNewKind(k); setEdit('new') }}>
    <Button ref={newButton} {...more}><Plus size={14} />New trigger<ChevronDown size={12} /></Button></KindMenu>

  const meta = (t: AgentTrigger) => {
    const mine = fires.filter(f => f.trigger_id === t.id)
    const last = mine[0], week = mine.filter(f => Date.now() - Date.parse(f.started_at) < WEEK).length
    const lastLine = last ? <Text as="span" whiteSpace="nowrap" color={last.status === 'failed' ? 'danger.solid' : 'fg.muted'}>Last: {stamp(last.started_at)} · {last.status}</Text> : <Text as="span" color="fg.muted">Not run yet</Text>
    const items = !t.enabled ? [lastLine] : t.kind === 'schedule' ? [<Text as="span" color="fg.muted">Next: {stamp(t.next_fire_at) || '—'}</Text>, lastLine]
      : [<Text as="span" color="fg.muted">{week} this week</Text>, lastLine]
    return items.map((item, i) => <Fragment key={i}>{i > 0 && <Text as="span" color="fg.muted" aria-hidden>·</Text>}{item}</Fragment>)
  }
  const failedCount = triggers.filter(t => failed.has(t.id)).length

  const back = <Button alignSelf="flex-start" variant="ghost" size="sm" px="0" color="fg.muted" fontWeight={500} onClick={onBack}>
    <ChevronLeft size={14} />Back to {contextAgent?.name ?? backTo}</Button>
  // An open card keeps the page's layout, so adding the first trigger does not remount it.
  if (!loading && !triggers.length && !card) return <Flex direction="column" justify="center" h="100%" maxW="560px" px="64px">
    {back}
    <Text fontSize="24px" fontWeight={600}>No triggers yet</Text>
    <Text mt="14px" fontSize="15px" color="fg.muted">Triggers start an agent for you — at a set time, when someone writes @varic in Slack, or when a message matches words you choose.</Text>
    {newTrigger({ mt: '20px', alignSelf: 'flex-start' })}
  </Flex>

  return <Flex direction="column" gap="14px" px="32px" py="20px" maxW="960px" w="100%" mx="auto">
    {back}
    <Flex align="flex-start" gap="16px">
      <Box flex="1"><Text as="h1" fontSize="24px" fontWeight={600} letterSpacing="-0.01em">Triggers</Text>
        <Text fontSize="13.5px" color="fg.muted">What starts your agents without you: a time, a mention, a message, a webhook, or the @varic router.</Text></Box>
      {running.length > 0 && <Button variant="outline" disabled={busy} onClick={() => void change(Promise.all(running.map(t => setOn(t, false))), 'Could not pause the triggers.')}><Pause size={14} />Pause all</Button>}
      {newTrigger({})}
    </Flex>
    {card}
    <SegmentedControl alignSelf="flex-start" size="sm" aria-label="Show" value={filter} onChange={v => setFilter(v as typeof filter)} items={[
      ...(contextAgent ? [{ value: 'agent', label: `For ${contextAgent.name} · ${forAgent.length}` }] : []),
      { value: 'all', label: `All · ${triggers.length}` },
      { value: 'failed', label: <>{failedCount > 0 && <Box w="7px" h="7px" borderRadius="full" bg="danger.solid" />}Failed · {failedCount}</> }]} />
    {error && <Flex gap="12px" align="center"><Text role="alert" color="danger.solid">{error}</Text><Button size="sm" variant="ghost" onClick={() => void load()}>Retry</Button></Flex>}
    {loading && <Text color="fg.muted">Loading triggers…</Text>}
    {visible.length > 0 && <Box role="list" aria-label="Triggers" borderBottomWidth="1px" borderColor="border.default">
      {visible.map(t => { const Icon = KIND_ICON[cardKind(t)]; const overlap = t.enabled ? clashes(everyTrigger, t.kind, t.config.channel_id, t.id) : []
        return <Flex key={t.id} role="listitem" aria-label={triggerName(t, pageHandle(), teamsBot)} align="center" gap="12px"
        py="12px" borderTopWidth="1px" borderColor="border.default">
        <Flex align="center" justify="center" w="30px" h="30px" flexShrink={0} borderRadius="7px" borderWidth="1px" borderColor={t.kind === 'router' ? 'accent.solid/30' : 'border.default'}
          bg={t.kind === 'router' ? 'accent.subtle' : 'bg.subtle'} color={t.kind === 'router' ? 'accent.solid' : 'fg.muted'}><Icon size={15} /></Flex>
        <Box flex="1" minW="0">
          <Button variant="ghost" h="auto" p="0" display="block" whiteSpace="normal" textAlign="left" fontWeight="normal" fontSize="14.5px" lineHeight="1.6"
            _hover={{ bg: 'transparent', textDecoration: 'underline', textDecorationColor: 'border.default' }} onClick={e => { opener.current = e.currentTarget; setEdit(t.id) }}>
            {sentence(t, teamsBot)}</Button>
          <Flex wrap="wrap" columnGap="6px" fontSize="12.5px" color="fg.muted" lineHeight="1.5">
            {meta(t)}</Flex>
          {overlap.length > 0 && <Text fontSize="12.5px" color="warning.solid" title={CLASH_RULE}>
            Overlaps with {overlap.map(o => o.agent_name).join(', ')}: only one runs per message</Text>}
        </Box>
        <Flex align="center" gap="8px" justify="flex-end" flexShrink={0}><Text fontSize="12.5px" color="fg.muted">{t.enabled ? 'On' : 'Paused'}</Text>
          <Switch disabled={busy} checked={t.enabled} onChange={on => void change(setOn(t, on), 'Could not change the trigger.')} aria-label={`${t.enabled ? 'Pause' : 'Resume'} ${triggerName(t, pageHandle(), teamsBot)}`} /></Flex>
      </Flex> })}
    </Box>}
    {!loading && triggers.length > 0 && !visible.length && <Text color="fg.muted" fontSize="13px">No triggers in this view.</Text>}
    {filter === 'agent' && contextAgent && failedCount > 0 && !forAgent.some(t => failed.has(t.id)) &&
      <Text fontSize="12.5px" color="fg.muted">Showing the triggers that start {contextAgent.name}. A failing one belongs to another agent — switch to All or Failed to see it.</Text>}
    {shownFires.length > 0 && <>
      <Flex align="baseline" gap="10px" mt="12px"><Text fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">Recent fires</Text>
        <Text fontSize="12.5px" color="fg.muted">Each opens the run in its agent’s thread</Text></Flex>
      <Box borderWidth="1px" borderColor="border.default" borderRadius="12px" overflow="hidden">
        {shownFires.map((f, i) => <Button key={f.turn_id} variant="ghost" w="100%" h="30px" px="16px" borderRadius="0" display="grid" gap="14px" alignItems="center"
          gridTemplateColumns="110px 16px 200px minmax(0, 1fr) 90px" textAlign="left" fontFamily="mono" fontSize="12.5px" fontWeight="normal"
          borderTopWidth={i ? '1px' : 0} borderColor="border.default" onClick={() => onRun(f.agent_id, f.turn_id)}>
          <Text color="fg.muted">{stamp(f.started_at)}</Text><FireIcon status={f.status} />
          <Text truncate>{f.kind || 'deleted trigger'} → {f.agent_name}</Text>
          <Text truncate color="fg.muted">{f.origin}</Text>
          <Text color={f.status === 'running' ? 'accent.solid' : f.status === 'failed' ? 'danger.solid' : 'fg.muted'}>
            {f.status === 'done' && f.ended_at ? duration(f.started_at, f.ended_at) : f.status === 'running' ? 'working' : f.status}</Text>
        </Button>)}
      </Box>
    </>}
  </Flex>
}

function duration(start: string, end: string) {
  const s = Math.round((Date.parse(end) - Date.parse(start)) / 1000)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}
