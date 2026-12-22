import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { ChevronLeft, FileDiff } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentInput, Approvals, AgentMessage, AgentProvider, AgentTurn, AgentsHealth, LocalAgent, TurnCheckpoint } from '../../../services/agentsLocalTypes'
import { devtoolsService } from '../../../services'
import type { Stream } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'
import { ChatThread } from '../AgentsLocalTab/ChatThread'
import { TurnComposer } from '../AgentsLocalTab/TurnComposer'
import { ApprovalsChip } from '../AgentsLocalTab/ComposerSettings'
import { lastContext } from '../AgentsLocalTab/ContextRing'
import { isActive } from '../AgentsLocalTab/turnPolling'
import { useTurnSettings } from '../AgentsLocalTab/turnSettings'
import { setupBlocker, setupNeeded } from '../AgentsLocalTab/AgentSetup'
import { agentScope } from '../AgentsLocalTab/agentScope'
import { Counts, RevertRow, StepCard } from './StepCard'
import { DiffPanel } from './DiffPanel'
import type { DiffSource } from './DiffPanel'
import { ShipBar, ShipButton } from './ShipBar'
import { ResizeHandle, usePanelWidth } from './ResizeHandle'
import { keepListShown, listShown, StreamList } from './StreamList'
import { StreamTitle } from './StreamTitle'
import { changeTotals, shipBar, tipOf, usageLine, usageTotals, waitFor } from './steps'

interface WorkstreamChatProps {
  projectId: number; stream: Stream; onBack: () => void; onRefresh: () => Promise<void>
  /** The project's workstreams, listed beside this one to switch to. */
  streams: Stream[]; onSelect: (id: number) => void
  /** A workstream action failed: said in the page's error line. */
  onError: (message: string) => void
}

/** Why the composer cannot send yet ('' = it can): the chat's AI account or engine is missing. */
function useBlocked(agent: LocalAgent) {
  const [got, setGot] = useState<{ providers: AgentProvider[] | null; health: AgentsHealth | null } | null>(null)
  useEffect(() => {
    let live = true
    Promise.all([service.providers(agentScope(agent)), service.health().catch(() => null)])
      .then(([providers, health]) => { if (live) setGot({ providers, health }) })
      .catch(() => { if (live) setGot({ providers: null, health: null }) })
    return () => { live = false }
  }, [agent.id])
  return got ? setupBlocker(setupNeeded(agent, got.providers, got.health), true) : 'Checking this workstream’s AI account…'
}

/** Keeps a scrolling thread at its end while its content grows or its room shrinks, so nothing
 *  new ends up out of sight; a reader who scrolled up is left where they are. */
function usePinnedToEnd() {
  const box = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  useEffect(() => {
    const el = box.current
    if (!el || !content.current) return
    const seen = new ResizeObserver(() => { if (pinned.current) el.scrollTop = el.scrollHeight })
    seen.observe(el)
    seen.observe(content.current)
    return () => seen.disconnect()
  }, [])
  const onScroll = () => { const el = box.current!; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48 }
  return { box, content, onScroll }
}

function Chat({ agent, projectId, stream, streams, onSelect, onError, onBack, onRefresh, onAgent }: WorkstreamChatProps & { agent: LocalAgent; onAgent: (agent: LocalAgent) => void }) {
  const build = stream.build!
  const session = build.session
  const [turns, setTurns] = useState<AgentTurn[] | null>(null)
  const [waiting, setWaiting] = useState<AgentMessage[]>([])
  const [error, setError] = useState('')
  // An action's failure (stop, retry, take back) is kept apart from the load error, which every poll clears.
  const [failed, setFailed] = useState('')
  // The open diff: one step's, or 'all' the workstream changed.
  const [diff, setDiff] = useState<{ turn: number | 'all'; path: string } | null>(null)
  const [whole, setWhole] = useState<{ tip: string; range?: TurnCheckpoint; error?: string } | null>(null)
  const thread = usePinnedToEnd()
  const [maximized, setMaximized] = useState(false)
  const request = useRef(0)
  const load = useCallback(async () => {
    const version = ++request.current
    try {
      const [rows, waits] = await Promise.all([service.sessionTurns(agent.id, session).then(r => r.reverse()), service.waiting(agent.id, session)])
      if (version === request.current) { setTurns(rows); setWaiting(waits); setError('') }
    } catch (e) { if (version === request.current) setError(extractError(e, 'Could not load the chat.')) }
  }, [agent.id, session])
  useEffect(() => { void load(); return () => { request.current++ } }, [load])
  // An undo carries no settings: the chat's picks are those of its last reply.
  const last = turns?.filter(t => t.source !== 'revert').pop()?.settings
  const turn = useTurnSettings(agent, last)
  const approvals: Approvals = build.approvals ?? 'ask'
  // A model pick is the builder's own: its provider and model are saved together, so the model the
  // picker shows is the one the next message runs on, whichever provider it is from.
  const pick = async (patch: Partial<AgentInput>) => {
    const { provider, model, effort, ...rest } = patch
    try {
      setFailed('')
      if (model !== undefined || provider !== undefined)
        onAgent(await service.updateAgent(agent.id, { provider: provider ?? agent.provider, model: model ?? agent.model, effort: effort ?? '' }))
      else if (effort !== undefined) onAgent(await service.updateAgent(agent.id, { effort }))
      if (Object.keys(rest).length) await turn.update(rest)
    } catch (e) { setFailed(extractError(e, 'Could not save that choice.')) }
  }
  const shown = { ...turn.agent, provider: agent.provider, model: agent.model, effort: agent.effort }
  const runs = { ...turn.value, model: agent.model, effort: agent.effort }
  const held = stream.build?.held ?? ''
  const blocked = useBlocked(agent) || held
  const [list, setList] = useState(listShown)
  const side = usePanelWidth('varic.workstreamList.width', 240, 180, 420)
  const changes = usePanelWidth('varic.workstreamChanges.width', 420, 320, 900)
  // The list says which workstreams are working or waiting for an approval: it is read again while shown.
  useEffect(() => {
    if (!list) return
    const timer = window.setInterval(() => void onRefresh(), 5000)
    return () => window.clearInterval(timer)
  }, [list, onRefresh])
  const running = turns?.find(t => t.status === 'running')
  const busy = !!turns?.some(t => isActive(t.status)) || waiting.length > 0
  useEffect(() => {
    const timer = window.setInterval(() => void load(), busy ? 1500 : 5000)
    return () => window.clearInterval(timer)
  }, [busy, load])
  const act = async (fn: () => Promise<unknown>, failure: string) => {
    try { setFailed(''); await fn(); await load() } catch (e) { setFailed(extractError(e, failure)) }
  }
  const send = async (message: string) => {
    if (running) {
      const r = await service.steer(running.id, message)
      await load()
      return r.steered ? 'Sent to the task that is running.' : 'Up next: it runs when the current task finishes.'
    }
    const r = await service.startTurn(agent.id, message, session, runs)
    await load()
    return r.queued ? 'Up next: it runs when the current task finishes.' : ''
  }
  const all = turns ?? []
  // The revert or ship asked for here: `turn` is the step being undone; `sent` once the workstream reports it.
  const [asked, setAsked] = useState<{ kind: 'revert' | 'ship'; turn?: number; sent?: boolean } | null>(null)
  const [refused, setRefused] = useState('')
  const bar = shipBar(build, all, asked && !asked.sent ? asked.kind : null)
  const wait = waitFor(busy, bar.busy) || held
  const start = async (kind: 'revert' | 'ship', step?: number) => {
    setAsked({ kind, turn: step })
    setRefused('')
    try {
      await (kind === 'ship' ? service.shipChat(agent.id, session) : service.revertTurn(step!))
      await onRefresh()
      setAsked(a => a && { ...a, sent: true })
      void load()
    } catch (e) {
      setAsked(null)
      setRefused(extractError(e, kind === 'ship' ? 'Could not ship this workstream.' : 'Could not revert this step.'))
    }
  }
  // While a revert or ship is under way the workstream is asked how it stands; when it ends, the chat is read again.
  useEffect(() => {
    if (!build.busy) return
    const timer = window.setInterval(() => void onRefresh(), 1500)
    return () => { window.clearInterval(timer); setAsked(null); void load() }
  }, [build.busy, onRefresh, load])
  const changed = changeTotals(all)
  const used = usageLine(usageTotals(all))
  const tip = tipOf(all)
  const wantAll = diff?.turn === 'all'
  useEffect(() => {
    if (!wantAll || !tip) return
    let on = true
    service.chatChanges(agent.id, session).then(range => { if (on) setWhole({ tip, range }) })
      .catch(e => { if (on) setWhole({ tip, error: extractError(e, 'This workstream’s changes could not be loaded.') }) })
    return () => { on = false }
  }, [wantAll, tip, agent.id, session])
  const step = diff ? all.find(t => t.id === diff.turn) : undefined
  const got = whole?.tip === tip ? whole : null
  const source: DiffSource | null = wantAll ? {
    key: `all:${tip}`, label: 'All changes', files: got?.range?.files ?? [], additions: got?.range?.additions, deletions: got?.range?.deletions,
    loading: !got, error: got?.error, patch: path => service.chatChanges(agent.id, session, path),
  } : step ? {
    key: String(step.id), files: step.checkpoint?.files ?? [], additions: step.checkpoint?.additions, deletions: step.checkpoint?.deletions,
    reverted: step.checkpoint?.reverted_by != null, patch: path => service.turnChanges(step.id, path),
  } : null
  const open = (t: AgentTurn, path = '') => setDiff({ turn: t.id, path })
  const close = () => { setDiff(null); setMaximized(false) }
  const toggle = () => { if (source) close(); else setDiff({ turn: 'all', path: '' }) }

  return <Flex direction="column" flex="1" minH="0" minW="0">
    <Flex align="center" gap="12px" h="44px" px="16px" flexShrink={0} borderBottomWidth="1px" borderColor="border.default">
      <StreamTitle stream={stream} projectId={projectId} onRenamed={onRefresh} />
      <Flex ml="auto" align="center" gap="12px" flexShrink={0} fontSize="12px" color="fg.muted">
        {used && <Text fontFamily="mono" title="Tokens and cost of this chat so far">{used}</Text>}
        {changed.files > 0 && <Flex align="center" gap="6px" title="What the steps that stand changed">
          <Text>{changed.files} {changed.files === 1 ? 'file' : 'files'}</Text><Counts additions={changed.additions} deletions={changed.deletions} /></Flex>}
        <Button variant="ghost" onClick={toggle} disabled={!tip} px="9px" h="28px" minH="28px" borderRadius="7px" fontSize="12px" fontWeight={700} gap="5px"
          borderWidth="1px" borderColor={source ? 'accent.solid' : 'border.default'} bg={source ? 'accent.subtle' : 'bg.surface'}
          color={source ? 'accent.solid' : 'fg.muted'} title="See everything this workstream changed" aria-pressed={!!source}><FileDiff size={12} />Changes</Button>
        <ShipButton build={build} bar={bar} branch={stream.base_branch} wait={wait} onShip={() => void start('ship')} />
      </Flex>
    </Flex>
    <Flex flex="1" minH="0" minW="0">
      {!(source && maximized) && <>
        <StreamList projectId={projectId} streams={streams} current={stream.id} onSelect={onSelect} onChanged={onRefresh} onError={onError}
          width={side.width} collapsed={!list} onCollapse={folded => { keepListShown(!folded); setList(!folded) }}
          onGone={() => { const next = streams.find(s => s.id !== stream.id); if (next) onSelect(next.id); else onBack() }} />
        {list ? <ResizeHandle edge="right" panel={side} label="Resize the list of workstreams" /> : <Box w="1px" flexShrink={0} bg="border.default" />}
      </>}
      <Flex direction="column" flex="1" minH="0" minW="0" display={source && maximized ? 'none' : 'flex'}>
        <Box ref={thread.box} onScroll={thread.onScroll} flex="1" minH="0" overflowY="auto" px="32px" pt="20px" pb="12px">
          <Flex ref={thread.content} direction="column" minH="100%">
          {error && <Flex gap="8px" align="center" mb="12px"><Text color="danger.solid" role="alert" fontSize="13px">{error}</Text>
            <Button size="sm" variant="ghost" onClick={() => void load()}>Try again</Button></Flex>}
          {failed && <Text mb="12px" color="danger.solid" role="alert" fontSize="13px">{failed}</Text>}
          {turns === null ? !error && <Text color="fg.muted">Loading chat…</Text>
            : !turns.length && !waiting.length ? <Flex direction="column" justify="flex-end" flex="1" pb="24px">
              <Text fontSize="14.5px" color="fg.muted">Say what to build. Each change is saved as a step you can review or undo.</Text></Flex>
              : <ChatThread turns={turns} agent={agent} agentName={agent.name} onNew={() => {}} onTrigger={() => {}} armed={{ model: agent.model, provider: agent.provider }}
                onRetryWith={(t, model) => void act(async () => { await pick({ model }); await service.startTurn(agent.id, t.prompt, session, { ...runs, model }) }, 'Could not retry the task.')}
                onRetry={id => void act(() => service.retryTurn(id), 'Could not retry the task.')}
                onSettled={() => void load()} onCancel={id => act(() => service.cancelTurn(id), 'Could not stop it.')}
                waiting={waiting} onTakeBack={id => void act(() => service.takeBack(id), 'Could not take it back.')}
                after={t => <StepCard turn={t} wait={wait} reverting={bar.busy === 'revert' && asked?.turn === t.id} onOpen={open} onRevert={s => void start('revert', s.id)} />}
                instead={t => t.source === 'revert' ? <RevertRow turn={t} of={all.find(o => o.id === t.checkpoint?.reverts)} /> : undefined} />}
          </Flex>
        </Box>
        <ShipBar build={build} bar={bar} branch={stream.base_branch} refused={refused} />
        <Box px="32px" pb="18px" flexShrink={0}>
          <TurnComposer agent={shown} onUpdate={pick} blocked={blocked} disabled={turns === null || !!bar.busy} working={!!running} onSend={send} context={lastContext(all)}
        stopping={!!running?.stopping} onStop={running ? () => act(() => service.cancelTurn(running.id), 'Could not stop it.') : undefined}
            extra={off => <ApprovalsChip value={approvals} disabled={off} scope="For this workstream, from the next message. A new workstream starts with your last choice."
              onChange={next => devtoolsService.setStreamApprovals(stream.id, next, projectId).then(onRefresh)} />} />
        </Box>
      </Flex>
      {source && diff && !maximized && <ResizeHandle edge="left" panel={changes} label="Resize the changes panel" />}
      {source && diff && <DiffPanel width={changes.width} source={source} selected={diff.path} onSelect={path => setDiff({ turn: diff.turn, path })}
        maximized={maximized} onToggleMaximize={() => setMaximized(m => !m)} onClose={close} />}
    </Flex>
  </Flex>
}

/** A workstream built by chatting: its chat, a step per reply that changed files, and Ship. */
export function WorkstreamChat({ projectId, stream, streams, onSelect, onError, onBack, onRefresh }: WorkstreamChatProps) {
  const agentId = stream.build!.agent_id
  const [agent, setAgent] = useState<LocalAgent | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    setError('')
    service.getAgent(agentId).then(setAgent).catch(e => setError(extractError(e, 'Could not open this workstream’s chat.')))
  }, [agentId])
  useEffect(() => { load() }, [load])
  if (agent) return <Chat agent={agent} projectId={projectId} stream={stream} streams={streams} onSelect={onSelect} onError={onError} onBack={onBack} onRefresh={onRefresh} onAgent={setAgent} />
  return <Flex direction="column" gap="10px" p="32px" align="flex-start">
    <Button variant="ghost" size="sm" px="4px" gap="2px" color="fg.muted" onClick={onBack}><ChevronLeft size={16} />Workstreams</Button>
    {error ? <Flex gap="8px" align="center"><Text role="alert" color="danger.solid" fontSize="13px">{error}</Text>
      <Button size="sm" variant="ghost" onClick={load}>Try again</Button></Flex> : <Text color="fg.muted">Loading chat…</Text>}
  </Flex>
}
