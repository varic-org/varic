import { useEffect, useState } from 'react'
import { Button, Flex, Text } from '@varic/ui'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { LocalAgent, AgentProvider, AgentsHealth } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { extractError } from '../../../utils/apiError'
import { setupBlocker, setupNeeded } from './AgentSetup'
import { AgentHome } from './AgentHome'
import { ChatView } from './ChatView'
import { fresh, peek } from './agentsCache'
import { agentScope, scopeKey } from './agentScope'

interface AgentDetailProps {
  agent: LocalAgent
  draft?: string
  onDraftSent: () => void
  health: AgentsHealth | null
  onCheck: () => void
  onNew: () => void
  onResetFocus: () => void
  triggers: AgentTrigger[] | null
  onTrigger: (id: number | 'new' | null) => void
  focusTurn?: number
  onEdit: () => void
  onRefresh: () => void
  onDelete: () => Promise<void>
  /** The workspace's name, for where it runs. */
  workspace: string
}

export function AgentDetail({ agent, workspace, draft, onDraftSent, health, onCheck, onResetFocus, triggers, onTrigger, focusTurn, onEdit, onRefresh, onDelete }: AgentDetailProps) {
  const [chat, setChat] = useState<number | null>(null)
  const scope = agentScope(agent)
  const key = scopeKey(scope)
  const [providers, setProviders] = useState(() => peek<AgentProvider[]>(`providers:${key}`) ?? null)
  const [checked, setChecked] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    fresh(`providers:${key}`, () => service.providers(scope)).then(ps => { if (live) setProviders(ps) })
      .catch(e => { if (live) setError(extractError(e, 'Could not load providers.')) })
    return () => { live = false }
  }, [key])
  useEffect(() => {
    if (focusTurn) service.getTurn(focusTurn).then(t => setChat(t.session)).catch(() => setChat(null))
  }, [focusTurn])
  const setup = setupNeeded(agent, providers, health)
  const blocked = providers ? setupBlocker(setup) : 'Checking this agent’s login…'
  const home = () => { setChat(null); onResetFocus() }
  const remove = async () => {
    try { await onDelete() } catch (e) { setError(extractError(e, 'Could not delete the agent.')) }
  }

  return <Flex direction="column" h="100%" minH="0">
    {confirmDelete && <Flex gap="10px" align="center" m="12px 32px 0" p="10px 14px" bg="danger.subtle" borderRadius="10px" role="alertdialog">
      <Text flex="1" fontSize="13.5px">Delete {agent.name} and all its chats?</Text>
      <Button size="sm" variant="danger" onClick={() => void remove()}>Delete</Button>
      <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>Keep it</Button>
    </Flex>}
    {error && <Text m="12px 32px 0" role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    {chat === null
      ? <AgentHome agent={agent} workspace={workspace} draft={draft} setup={setup} checked={checked} blocked={blocked} triggers={triggers} onTrigger={onTrigger}
        onOpen={setChat} onStarted={s => { setChat(s); onRefresh() }} onDraftSent={onDraftSent} onEdit={onEdit} onDelete={() => setConfirmDelete(true)}
        onCheck={() => { onCheck(); setChecked('just now') }} />
      : <ChatView key={chat} agent={agent} session={chat} blocked={blocked} focusTurn={focusTurn} triggers={triggers} onBack={home} onNew={home}
        onTrigger={id => onTrigger(id)} onRefresh={onRefresh} />}
  </Flex>
}
