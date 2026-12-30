// An agent's page: the header and its tabs, the center view (Activity, Chats, Usage, Memory), and
// the inspector on the right, where its settings change in place. A just-made agent opens on its
// setup instead of the header and tabs, with the inspector open beside it.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Modal, ModalBody, ModalFooter, ModalHeader, ModalTitle, Text } from '@varic/ui'
import { agentsLocalService as service, onBox } from '../../../services/agentsLocalService'
import type { AgentProvider, AgentsHealth, LocalAgent } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { extractError } from '../../../utils/apiError'
import { setupBlocker, setupNeeded } from './AgentSetup'
import { AgentHeader } from './AgentHeader'
import type { AgentView } from './AgentHeader'
import { INSPECTOR_ID, TABS } from './AgentHeader'
import { ActivityView } from './Activity'
import { ChatList, isChat } from './ChatList'
import { ChatView } from './ChatView'
import { Inspector } from './Inspector'
import { Mini } from './Inspector/Mini'
import { pageHandle } from '../../../components/SlackConnect/useSlack'
import { InstructionsEditor } from './InstructionsEditor'
import { MemoryView } from './MemoryView'
import { AgentForm } from './AgentForm'
import { UsageView } from './UsageView'
import { fresh, peek } from './agentsCache'
import { agentKey, agentScope, providersKey, scopeKey } from './agentScope'
import { AiCreate } from './AiCreate'
import { useAiCreate } from './AiCreate/useAiCreate'
import type { FormValues } from './AiCreate/useAiCreate'
import { readSaved, writeSaved } from './AiCreate/saved'

const DETAILS = 'varic.agents.details'
const shown = () => { try { return localStorage.getItem(DETAILS) !== 'off' } catch { return true } }
// With Create via AI open, the inspector sits beside the form only when both fit, else below it.
const WIDE = '@container (min-width: 860px)'

interface AgentDetailProps {
  agent: LocalAgent
  health: AgentsHealth | null
  onCheck: () => void
  onResetFocus: () => void
  triggers: AgentTrigger[] | null
  agents: LocalAgent[]
  failed: Set<number>
  onTriggersChanged: () => Promise<void> | void
  onFlipTrigger: (id: number, enabled: boolean) => Promise<void>
  onRun: (agentId: number, turnId: number) => void
  onTrigger: (id: number | 'new' | null) => void
  /** A run to open in its chat (a trigger's Test it, a Recent fire). */
  focusTurn?: number
  onSaved: (agent: LocalAgent) => void
  onRefresh: () => void
  onDelete: () => Promise<void>
  /** Just made: its setup is the center until it is saved, skipped or cancelled. */
  setup?: { onSave: (patch: { name: string; instructions: string }, start: boolean) => Promise<void>; onCancel: () => void
    onAi: (open: boolean) => void }
}

export function AgentDetail({ agent, agents, failed, onTriggersChanged, onFlipTrigger, onRun, health, onCheck, onResetFocus, triggers, onTrigger, focusTurn, onSaved, onRefresh, onDelete, setup: settingUp }: AgentDetailProps) {
  const [view, setView] = useState<AgentView>(focusTurn ? 'chats' : 'activity')
  const [chat, setChat] = useState<number | null>(null)
  const [runId, setRunId] = useState<number | null>(null)
  const [chats, setChats] = useState<number | null>(null)
  const [details, setDetails] = useState(() => !!settingUp || shown())
  const scope = agentScope(agent)
  const key = scopeKey(scope)
  // Kept with the place it lists: moved to another project, null until that project's arrive.
  const [got, setGot] = useState<{ key: string; providers: AgentProvider[] } | null>(null)
  const providers = got?.key === key ? got.providers : peek<AgentProvider[]>(providersKey(scope)) ?? null
  const [checked, setChecked] = useState('')
  const [recheck, setRecheck] = useState(0)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [error, setError] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const keep = useRef<HTMLButtonElement>(null)
  // What opened a sub-view (Edit instructions, Memory), to return focus to on the way back.
  const opener = useRef<HTMLElement | null>(null)
  // Opened from Home, the rail or its setup: focus lands on its name, not the page's top.
  const isNew = !!settingUp
  useEffect(() => { if (!isNew) heading.current?.focus() }, [isNew])
  useEffect(() => {
    let live = true
    fresh(providersKey(scope), () => service.providers(scope)).then(ps => { if (live) setGot({ key, providers: ps }) })
      .catch(e => { if (live) setError(extractError(e, 'Could not load providers.')) })
    return () => { live = false }
  }, [key, recheck])
  useEffect(() => {
    let live = true
    fresh(agentKey('chats', agent), () => service.sessions(agent.id)).then(r => { if (live) setChats(r.filter(isChat).length) }).catch(() => {})
    return () => { live = false }
  }, [agent.id, agent.last_turn?.session])
  useEffect(() => {
    if (focusTurn) service.getTurn(focusTurn).then(t => { setView('chats'); setChat(t.session) }).catch(() => setChat(null))
  }, [focusTurn])
  const setup = setupNeeded(agent, providers, health)
  const blocked = providers ? setupBlocker(setup) : 'Checking this agent’s login…'
  const go = (v: AgentView) => { setView(v); setChat(null); setRunId(null); onResetFocus() }
  const into = (v: AgentView) => { opener.current = document.activeElement as HTMLElement | null; go(v) }
  const backOut = () => {
    go('activity')
    const to = opener.current
    window.setTimeout(() => (to?.isConnected ? to : heading.current)?.focus())
  }
  const openChat = (session: number) => { setView('chats'); setChat(session) }
  const toggleDetails = () => setDetails(d => { try { localStorage.setItem(DETAILS, d ? 'off' : 'on') } catch { /* private window */ } return !d })
  const remove = async () => {
    try { await onDelete() } catch (e) { setError(extractError(e, 'Could not delete the agent.')) }
  }
  const folder = agent.workdir.split(/[\\/]/).filter(Boolean).pop()
  const openFolder = async () => {
    const r = await window.varic?.openFolder?.(agent.workdir).catch(() => null)
    if (r && !r.ok) setError(r.error || 'Could not open the folder.')
  }
  const mine = triggers ?? []
  const check = () => { onCheck(); setRecheck(n => n + 1); setChecked('just now') }
  // Create via AI: its chat outlives the panel for this setup; an apply fills the form and marks the inspector.
  // Kept for the session: a reload or another tab comes back to the chat and what was typed.
  const [kept] = useState(() => settingUp ? readSaved(agent.id) : {})
  const [aiOpen, setAiOpen] = useState(!!kept.open)
  const aiButton = useRef<HTMLButtonElement>(null)
  const typed = useRef<FormValues>(kept.form ?? { name: agent.name, instructions: agent.instructions })
  // What the last apply wrote: instructions still equal to it are not the person's own.
  const aiWrote = useRef(kept.aiWrote ?? '')
  const [fill, setFill] = useState<Partial<FormValues> & { n: number }>({ ...kept.form, n: 0 })
  const [filled, setFilled] = useState<{ sections: string[]; n: number } | null>(null)
  const aiChat = useAiCreate({ agent, triggers, kept: !!settingUp, form: useCallback(() => typed.current, []), onSaved, onTriggersChanged,
    onFill: useCallback((v: Partial<FormValues>) => { if (v.instructions) { aiWrote.current = v.instructions; writeSaved(agent.id, { aiWrote: v.instructions }) } setFill(f => ({ ...v, n: f.n + 1 })) }, [agent.id]),
    onFilled: useCallback((sections: string[]) => setFilled(f => ({ sections, n: (f?.n ?? 0) + 1 })), []) })
  const closeAi = () => { setAiOpen(false); window.setTimeout(() => aiButton.current?.focus()) }
  const ai = !!settingUp && aiOpen
  useEffect(() => { if (settingUp) writeSaved(agent.id, { open: aiOpen }) }, [aiOpen])
  useEffect(() => { settingUp?.onAi(ai); return () => settingUp?.onAi(false) }, [ai])

  const center = view === 'activity'
    ? <Box flex="1" minH="0" overflowY="auto" position="relative"><ActivityView agent={agent} triggers={mine} blocked={blocked} runId={runId} onRun={setRunId}
      onChat={openChat} onTrigger={id => onTrigger(id)} onRefresh={onRefresh} /></Box>
    : view === 'usage' ? <UsageView agent={agent} onOpen={openChat} onRun={id => { setView('activity'); setRunId(id) }} />
    : view === 'instructions' ? <InstructionsEditor agent={agent} onSaved={onSaved} onClose={backOut} />
    : view === 'memory' ? <MemoryView agent={agent} onStarted={s => { openChat(s); onRefresh() }} />
    : chat === null
      ? <ChatList agent={agent} triggers={triggers} blocked={blocked} onOpen={openChat} onCount={setChats}
        onStarted={s => { openChat(s); onRefresh() }} />
      : <ChatView key={chat} agent={agent} session={chat} blocked={blocked} focusTurn={focusTurn} triggers={triggers}
        onBack={() => go('chats')} onNew={() => go('chats')} onTrigger={id => onTrigger(id)} onRefresh={onRefresh} />

  const form = settingUp && <AgentForm agent={agent} details={details} onDetails={toggleDetails} onSave={settingUp.onSave} onCancel={settingUp.onCancel}
    onRename={async n => onSaved(await service.updateAgent(agent.id, { name: n }))}
    ai={{ open: aiOpen, applying: aiChat.applying, button: aiButton, onToggle: () => aiOpen ? closeAi() : setAiOpen(true) }} fill={fill} onChange={v => { typed.current = v; writeSaved(agent.id, { form: v }) }} />
  const inspector = <Inspector agent={agent} triggers={triggers} agents={agents} failed={failed} onTriggersChanged={onTriggersChanged} onFlipTrigger={onFlipTrigger} onRun={onRun} providers={providers} health={health} setup={setup} checked={checked} isNew={isNew}
    onCheck={check} onSaved={onSaved} onInstructions={() => into('instructions')} onTriggers={() => onTrigger(null)}
    onMemory={() => into('memory')} onDelete={() => setConfirmDelete(true)} filled={filled} />

  return <Flex direction="column" h="100%" minH="0">
    <Modal open={confirmDelete} onOpenChange={o => { if (!o) setConfirmDelete(false) }} size="sm" initialFocusEl={() => keep.current}>
      <ModalHeader><ModalTitle>Delete {agent.name} and all its chats?</ModalTitle></ModalHeader>
      <ModalBody><Text fontSize="13.5px" color="fg.muted">{agent.working ? 'It is working now. Stop its run first, then delete it.'
        : 'Its work already in your repo stays there.'}</Text></ModalBody>
      <ModalFooter>
        <Button ref={keep} variant="ghost" onClick={() => setConfirmDelete(false)}>Keep it</Button>
        <Button variant="danger" disabled={agent.working > 0} onClick={() => { setConfirmDelete(false); void remove() }}>Delete</Button>
      </ModalFooter>
    </Modal>
    {error && <Text m="12px 32px 0" role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    <Flex flex="1" minH="0">
      <Flex flex="1" minW="0" minH="0" overflowY={ai ? 'auto' : undefined} css={ai ? { containerType: 'inline-size' } : undefined}>
        <Flex flex="1" minW="0" minH={ai ? '100%' : '0'} direction={ai ? 'column' : { base: 'column', lg: 'row' }}
          css={ai ? { [WIDE]: { flexDirection: 'row', height: '100%' } } : undefined}>
          <Flex direction="column" flex={ai ? 'none' : '1'} minW="0" minH="0" css={ai ? { [WIDE]: { flex: '1 1 0' } } : undefined}>
            {settingUp ? form : <>
            <AgentHeader agent={agent} view={view} chats={chats} details={details} onView={go} onMessage={() => go('chats')}
              sub={view === 'memory' ? { title: 'Memory', onBack: backOut } : view === 'instructions' ? { title: 'Edit instructions', onBack: backOut } : undefined}
              headingRef={heading} onDetails={toggleDetails} onMemory={() => into('memory')} onInstructions={() => into('instructions')} onDelete={() => setConfirmDelete(true)}
              onOpenFolder={window.varic?.openFolder && folder && !onBox() ? () => void openFolder() : undefined} />
            <Flex role={TABS.some(([k]) => k === view) ? 'tabpanel' : undefined} aria-label={TABS.find(([k]) => k === view)?.[1]}
              direction="column" flex="1" minH="0">{center}</Flex></>}
          </Flex>
          {ai ? <Box id={INSPECTOR_ID} position="relative" bg="bg.subtle" borderColor="border.default" borderTopWidth="1px"
            css={{ [WIDE]: { width: '360px', flexShrink: 0, overflowY: 'auto', borderTopWidth: 0, borderLeftWidth: '1px' } }}>{inspector}</Box>
            : <Box id={INSPECTOR_ID} w={details ? { base: '100%', lg: '360px', xl: '420px' } : '56px'} display={details ? 'block' : { base: 'none', lg: 'block' }}
              flexShrink={0} overflowY="auto" position="relative" borderLeftWidth={{ base: 0, lg: '1px' }} borderTopWidth={{ base: '1px', lg: 0 }} borderColor="border.default" bg="bg.subtle">
              {details ? inspector
                : <Mini agent={agent} triggers={mine} bot={pageHandle()} ready={!setup} onOpen={() => { toggleDetails(); window.setTimeout(() => document.querySelector<HTMLElement>(`[aria-controls="${INSPECTOR_ID}"]`)?.focus()) }} />}
            </Box>}
        </Flex>
      </Flex>
      {ai && settingUp && <AiCreate chat={aiChat} agent={agent} runs={onBox() ? 'cloud' : 'computer'} typed={() => !!typed.current.instructions.trim() && typed.current.instructions.trim() !== aiWrote.current} onClose={closeAi} />}
    </Flex>
  </Flex>
}
