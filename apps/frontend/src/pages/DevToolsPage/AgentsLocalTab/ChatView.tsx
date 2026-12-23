import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { ChevronLeft, Plus } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentMessage, AgentSession, AgentTurn, LocalAgent } from '../../../services/agentsLocalTypes'
import { useTurnSettings } from './turnSettings'
import { extractError } from '../../../utils/apiError'
import { ChatThread } from './ChatThread'
import { TurnComposer } from './TurnComposer'
import { lastContext } from './ContextRing'
import { isActive } from './turnPolling'
import { SourceChip, chatTitle, clock, slackOrigin, sourceLabel, startedBy } from './threadParts'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { ChatMenu, DeleteConfirm, RenameField, useChatEdit } from './ChatActions'
import { fresh, peek } from './agentsCache'
import { agentKey } from './agentScope'

interface ChatViewProps {
  agent: LocalAgent
  session: number
  blocked: string
  focusTurn?: number
  triggers: AgentTrigger[] | null
  onBack: () => void
  onNew: () => void
  onTrigger: (id: number) => void
  onRefresh: () => void
}

export function ChatView({ agent, session, blocked, focusTurn, triggers, onBack, onNew, onTrigger, onRefresh }: ChatViewProps) {
  const key = `turns:${agent.id}:${session}`
  const [turns, setTurns] = useState(() => peek<AgentTurn[]>(key) ?? null)
  const [waiting, setWaiting] = useState<AgentMessage[]>([])
  const [error, setError] = useState('')
  // An action's failure (stop, retry, take back) is kept apart from the chat's load error, which every poll clears.
  const [failed, setFailed] = useState('')
  const request = useRef(0)
  const load = useCallback(async () => {
    const version = ++request.current
    try {
      const [rows, waits] = await Promise.all([fresh(key, () => service.sessionTurns(agent.id, session).then(r => r.reverse())),
        service.waiting(agent.id, session)])
      if (version === request.current) { setTurns(rows); setWaiting(waits); setError('') }
    } catch (e) { if (version === request.current) setError(extractError(e, 'Could not load the chat.')) }
  }, [agent.id, session, key])
  useEffect(() => { void load(); return () => { request.current++ } }, [load])
  const turn = useTurnSettings(agent, turns?.[turns.length - 1]?.settings)
  const running = turns?.find(t => t.status === 'running')
  const busy = turns?.some(t => isActive(t.status)) || waiting.length > 0
  useEffect(() => {
    const timer = window.setInterval(() => void load(), busy ? 1500 : 5000)
    return () => window.clearInterval(timer)
  }, [busy, load])
  const act = async (fn: () => Promise<unknown>, failure: string) => {
    try { setFailed(''); await fn(); await load(); onRefresh() } catch (e) { setFailed(extractError(e, failure)) }
  }
  const send = async (message: string) => {
    if (running) {
      const r = await service.steer(running.id, message)
      await load()
      return r.steered ? 'Sent to the task that is running.' : 'Up next: it runs when the current task finishes.'
    }
    const r = await service.startTurn(agent.id, message, session, turn.value)
    await load()
    onRefresh()
    return r.queued ? 'Up next: it runs when the current task finishes.' : ''
  }
  const first = turns?.[0]
  const [row, setRow] = useState(() => peek<AgentSession[]>(agentKey('chats', agent))?.find(c => c.session === session))
  const loadTitle = useCallback(() => fresh(agentKey('chats', agent), () => service.sessions(agent.id)).then(all => setRow(all.find(c => c.session === session))).catch(() => {}), [agent.id, session])
  const title = row ? chatTitle(row, agent, triggers) : ''
  useEffect(() => { void loadTitle() }, [loadTitle])
  const edit = useChatEdit(agent.id, () => { if (edit.deleting === session) onBack(); else void loadTitle() })
  const slack = first && slackOrigin(first.origin)
  // Until the chat's title is read, a Slack prompt would show the history around its message.
  const name = title || (slack ? '' : first?.prompt) || ''
  const started = !first ? '' : slack ? `Started by ${slack.who || 'someone'} · ${first.settings?.quiet ? 'works quietly, nothing is posted in the thread' : 'replies go back to the thread'}`
    : first.source === 'trigger' ? `Started by ${startedBy(first, triggers)} · ${new Date(first.started_at ?? '').toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })}`
      : first.source === 'cli' ? `Started from the CLI · ${clock(first.started_at)}` : `Started by you · ${clock(first.started_at)}`

  return <Flex direction="column" h="100%" minH="0">
    <Flex align="flex-start" gap="16px" px="32px" pt="20px" pb="4px">
      <Flex direction="column" gap="4px" flex="1" minW="0">
        <Button alignSelf="flex-start" variant="ghost" size="sm" h="auto" px="0" gap="2px" color="fg.muted" fontWeight={500} fontSize="13px" bg="transparent"
          _hover={{ bg: 'transparent', color: 'fg.default' }} onClick={onBack}><ChevronLeft size={16} />All chats</Button>
        {edit.renaming === session ? <RenameField edit={edit} session={session} />
          : <Text as="h1" fontSize="20px" fontWeight={600} letterSpacing="-0.01em" truncate title={name}>{name || 'Chat'}</Text>}
        {first && <Flex align="center" gap="6px" fontSize="12.5px" color="fg.muted" wrap="wrap">
          {first.source !== 'ui' && <SourceChip>{sourceLabel(first.source, first.origin, first.trigger_id == null ? row?.by ?? first.by : '')}{slack ? ' thread' : ''}</SourceChip>}
          <Text>{started} · each reply is also a run in Activity</Text>
          {first.trigger_id != null && <>·<Button variant="link" size="sm" fontSize="12.5px" color="fg.default" textDecoration="underline"
            onClick={() => onTrigger(first.trigger_id!)}>Edit trigger</Button></>}
        </Flex>}
      </Flex>
      <Button variant="ghost" onClick={onNew}><Plus size={14} />New chat</Button>
      <ChatMenu running={!!busy} onRename={() => edit.rename(session, name)} onDelete={() => edit.askDelete(session)} />
    </Flex>
    {edit.deleting === session && <Box px="32px" pt="10px"><DeleteConfirm edit={edit} session={session} /></Box>}
    {edit.error && <Text px="32px" pt="8px" role="alert" fontSize="13px" color="danger.solid">{edit.error}</Text>}
    <Box flex="1" minH="0" overflowY="auto" px="32px" pt="20px" pb="12px">
      {error && <Flex gap="8px" align="center" mb="12px"><Text color="danger.solid" role="alert" fontSize="13px">{error}</Text>
        <Button size="sm" variant="ghost" onClick={() => void load()}>Try again</Button></Flex>}
      {failed && <Text mb="12px" color="danger.solid" role="alert" fontSize="13px">{failed}</Text>}
      {turns === null && !error ? <Text color="fg.muted">Loading chat…</Text>
        : turns && <ChatThread turns={turns} agent={agent} agentName={agent.name} armed={{ model: turn.value.model, provider: turn.agent.provider }}
          onRetryWith={(t, model) => void act(async () => { await turn.update({ model }); await service.startTurn(agent.id, t.prompt, session, { ...turn.value, model }) }, 'Could not retry the task.')} onNew={onNew} focusTurn={focusTurn}
          onTrigger={onTrigger} onRetry={id => void act(() => service.retryTurn(id), 'Could not retry the task.')}
          onSettled={() => { void load(); onRefresh() }} onCancel={id => act(() => service.cancelTurn(id), 'Could not stop it.')}
          waiting={waiting} onTakeBack={id => void act(() => service.takeBack(id), 'Could not take it back.')} />}
    </Box>
    <Box px="32px" pb="18px">
      <TurnComposer agent={turn.agent} onUpdate={turn.update} blocked={blocked} disabled={turns === null} working={!!running} onSend={send} context={lastContext(turns ?? [])}
        stopping={!!running?.stopping} onStop={running ? () => act(() => service.cancelTurn(running.id), 'Could not stop it.') : undefined}
        hint={slack ? 'Continues this chat · not posted to Slack' : undefined} />
    </Box>
  </Flex>
}
