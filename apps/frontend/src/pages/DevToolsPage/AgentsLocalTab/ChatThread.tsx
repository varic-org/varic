import { onBox } from '../../../services/agentsLocalService'
import { Fragment, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { ChevronDown, ChevronRight, Folder, Plus, X } from '@varic/ui/icons'
import type { AgentMessage, AgentTurn, LocalAgent } from '../../../services/agentsLocalTypes'
import { StepRow } from './StepRow'
import { NEEDS_APPROVAL } from './runRows'
import { elapsed, lastModel, modelChanges, pairSteps, pendingApprovals, stepCount } from './turnPresentation'
import { isActive } from './turnPolling'
import { useTurnSteps } from './useTurnSteps'
import { CopyButton } from './CopyButton'
import { AnswerMarkdown } from '../ChatTab/AnswerMarkdown'
import { TurnFailure } from './TurnFailure'
import { ApprovalCards } from './ApprovalCards'
import { Bubble, Reply, StatusChip, UserMessage } from './threadParts'
import { EFFORTS, permissionLabel } from './agentOptions'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import { HiddenNote } from '../../../components/HiddenNote'
import { hiddenSentence, isHidden } from '../../../utils/connectionAccess'

const tokens = (n = 0) => n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)
const usageLabel = ({ input = 0, cached = 0, output = 0, cost = 0 }: NonNullable<AgentTurn['usage']>) =>
  [`${tokens(input)} in`, cached && `${Math.round(cached / input * 100)}% cached`, `${tokens(output)} out`,
    cost > 0 && `$${cost.toFixed(cost < 0.01 ? 4 : 2)}`].filter(Boolean).join(' · ')

const RECENT = 3
const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase' } as const

interface TurnBlockProps {
  readOnly?: boolean
  agent: LocalAgent
  onRetryWith: (turn: AgentTurn, model: string) => void
  turn: AgentTurn
  onSettled: () => void
  onCancel: (id: number) => Promise<unknown> | void
  onRetry: (id: number) => void
  onTrigger: (id: number) => void
  superseded?: boolean
  /** Drawn under the turn's answer, from the chat's own row: the settled copy here is never read again. */
  after?: (turn: AgentTurn) => ReactNode
}

function Fold({ open, onClick, children }: { open: boolean; onClick: () => void; children: string }) {
  return <Button variant="ghost" size="sm" h="auto" px="0" py="2px" gap="6px" alignSelf="flex-start" fontSize="12.5px"
    color="fg.muted" _hover={{ bg: 'transparent', color: 'fg.default' }} aria-expanded={open} onClick={onClick}>
    {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}{children}</Button>
}

export function TurnBlock({ agent, readOnly, onRetryWith, turn, onSettled, onRetry, onTrigger, superseded, after }: TurnBlockProps) {
  const { turn: settled, steps, live, error, hiddenBy } = useTurnSteps(turn.id, () => { if (isActive(turn.status)) onSettled() })
  const current = settled ?? turn
  const active = isActive(current.status)
  const failed = current.status === 'failed'
  // Hidden from this reader: steps are [] and the answer blank, so status says what it does.
  const shut = isHidden(current) ? current.hidden_by! : hiddenBy
  const hide = shut.length > 0
  const asks = active && (hide ? !!current.waiting : pendingApprovals(steps).length > 0)
  const [open, setOpen] = useState(active)
  const [earlier, setEarlier] = useState(false)
  useEffect(() => { setOpen(active) }, [active])
  const work = pairSteps(steps, current.final_text)
  const tools = work.filter(w => w.step.kind === 'tool_call' || w.step.kind === 'error').length
  const took = elapsed(current.started_at, current.ended_at)
  const replied = !!current.reply_to && Object.keys(current.reply_to).length > 0
  const said = (current.final_text ?? '').trim()
  const silent = !said || /^NOTHING\b/i.test(said)
  const meta = hide ? (failed ? `stopped after ${took}` : [took, !active && replied && 'replied in Slack thread'].filter(Boolean).join(' · '))
    : active ? `${took} · step ${tools + 1}` : failed ? `stopped after ${took} · at step ${tools}`
    : [took, replied && (silent ? 'said nothing in Slack' : 'replied in Slack thread')].filter(Boolean).join(' · ')
  const hidden = active && !earlier && work.length > RECENT + 1 ? work.length - RECENT : 0
  // Whose model id this is: the provider the turn ran on, or the agent's while it has not run yet.
  const ranOn = current.settings?.provider ?? (active ? agent.provider : undefined)
  // Every agent names its model (R740): the one it ran on, else the one it was sent with.
  const ranModel = current.usage?.model || current.settings?.model || (active ? agent.model : '')
  return <Flex direction="column" gap="18px" id={`agent-turn-${turn.id}`}>
    <UserMessage turn={current} onTrigger={onTrigger} />
    <Reply failed={failed}>
      <Flex align="center" gap="10px" fontSize="12.5px" color="fg.muted">
        <StatusChip tone={failed ? 'failed' : asks ? 'waiting' : active ? 'working' : 'done'}>{asks ? NEEDS_APPROVAL : active ? 'working' : current.status}</StatusChip>
        <Text>{meta}</Text>
        {current.settings && <Text fontFamily="mono" fontSize="12px" color="fg.subtle" title="What this reply ran with">
          {[ranModel && modelIdLabel(ranModel, ranOn), current.settings.effort && EFFORTS.find(e => e.value === current.settings!.effort)?.label].filter(Boolean).join(' · ')}</Text>}
        {!!current.usage?.input && <Text fontFamily="mono" fontSize="12px" color="fg.subtle" title="Tokens this reply used">{usageLabel(current.usage)}</Text>}
        {!active && work.length > 0 && <Fold open={open} onClick={() => setOpen(o => !o)}>{`${open ? 'Hide' : 'Show'} ${stepCount(work.length)}`}</Fold>}
      </Flex>
      {error && <Text role="alert" color="danger.solid">{error}</Text>}
      {!readOnly && <ApprovalCards steps={steps} active={active} />}
      {(open || failed) && work.length > 0 && <Flex direction="column" gap="1px">
        {hidden > 0 && <Fold open={false} onClick={() => setEarlier(true)}>{`${hidden} earlier steps`}</Fold>}
        {work.slice(hidden).map(({ step, result, next }) => <StepRow key={step.id} step={step} result={result} next={next} working={active} />)}
      </Flex>}
      {hide && <HiddenNote sentence={hiddenSentence(shut, asks ? 'waiting' : 'reply')} live={active} />}
      {hide && failed && !readOnly && !superseded && <Button size="sm" variant="outline" mt="4px" alignSelf="flex-start"
        onClick={() => onRetry(current.id)}>Retry</Button>}
      {failed && !readOnly && !hide && <TurnFailure agent={agent} turn={current} steps={steps} superseded={superseded} onRetry={() => onRetry(current.id)} onRetryWith={m => onRetryWith(current, m)} />}
      {readOnly && failed && current.error && <Text color="danger.solid" fontSize="13px">{current.error}</Text>}
      {isActive(current.status) && live && <Box fontSize="14px" lineHeight="1.6" aria-live="polite">
        <AnswerMarkdown>{live}</AnswerMarkdown>
        <Box as="span" display="inline-block" w="7px" h="15px" ml="2px" bg="fg.muted" verticalAlign="text-bottom" animation="pulse 1s ease-in-out infinite" />
      </Box>}
      {current.final_text && <Box fontSize="14px" lineHeight="1.6">
        <AnswerMarkdown>{current.final_text}</AnswerMarkdown>
        <Flex justify="flex-end" gap="4px" mt="4px" color="fg.muted"><CopyButton text={current.final_text} />
          {work.some(w => w.step.name === 'edit' || w.step.name === 'write') && <Button size="sm" variant="ghost" disabled title="Coming soon"><Folder size={14} />Open file</Button>}</Flex>
      </Box>}
      {after?.(turn)}
    </Reply>
  </Flex>
}

function Divider({ left, right, dashed, center }: { left?: ReactNode; right?: ReactNode; dashed?: boolean; center?: ReactNode }) {
  const line = <Box flex="1" borderTopWidth="1px" borderStyle={dashed ? 'dashed' : 'solid'} borderColor={dashed ? 'info.solid/50' : 'border.default'} />
  if (center) return <Flex align="center" gap="10px" fontSize="12px" color="fg.muted" role="separator">{line}{center}{line}</Flex>
  return <Flex align="center" gap="10px" fontSize="12px" color="fg.muted">{left ?? line}{left ? line : right}{left ? right : line}</Flex>
}

const day = (iso: string) => {
  const d = new Date(iso), today = new Date().toDateString() === d.toDateString()
  return `${today ? 'Today' : d.toLocaleDateString([], { month: 'short', day: 'numeric' })} · ${d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
}
const GAP = 2 * 60 * 60 * 1000

interface ChatThreadProps extends Omit<TurnBlockProps, 'turn'> {
  turns: AgentTurn[]; agentName: string; onNew: () => void; focusTurn?: number
  /** The model the next message will run on: shown as a change as soon as it differs from the last reply's. */
  armed?: { model: string; provider?: string }
  /** Messages that wait for the chat's run to end; `onTakeBack` removes one. */
  waiting?: AgentMessage[]; onTakeBack?: (eventId: number) => void
  /** A turn drawn its own way; nothing returned draws it as a turn. */
  instead?: (turn: AgentTurn) => ReactNode
}
export function ChatThread({ turns, agentName, onNew, focusTurn, waiting = [], onTakeBack, instead, armed, ...actions }: ChatThreadProps) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (focusTurn) document.getElementById(`agent-turn-${focusTurn}`)?.scrollIntoView({ block: 'center' })
    else end.current?.scrollIntoView({ block: 'end' })
  }, [turns.length, waiting.length, focusTurn])
  if (!turns.length && actions.readOnly) return <Text color="fg.muted">This chat has no turns.</Text>
  if (!turns.length) return <Flex direction="column" justify="flex-end" h="100%" maxW="520px" pb="24px">
    <Text fontSize="20px" fontWeight={600}>Ask {agentName} about this project</Text>
    <Text color="fg.muted" mt="10px" fontSize="14.5px">
      {agentName} can {permissionLabel(actions.agent.tools) === 'Read only' ? 'read and search this project’s folder. It won’t change anything unless you allow it from the Read only menu in the message box.'
        : 'work in this project’s folder with the permissions shown in the message box.'}</Text>
    <Text color="fg.muted" mt="8px" fontSize="14.5px">For work you’ll hand off more than once, make an agent with its own instructions and permissions.</Text>
    <Button mt="16px" variant="outline" alignSelf="flex-start" onClick={onNew}><Plus size={14} />New agent</Button>
  </Flex>
  const queued = turns.filter(t => t.status === 'queued')
  const ran = turns.filter(t => t.status !== 'queued')
  const wait = ran.some(t => t.status === 'running') ? null
    : onBox() ? 'Waiting for a free slot on the worker' : 'Starting…'
  const changed = modelChanges(ran)
  const before = lastModel(ran)
  const next = armed?.model && before && armed.model !== before && !ran.some(t => t.status === 'running') && !queued.length ? armed : null
  return <Flex direction="column" gap="18px">
    {ran.map((t, i) => {
      const prev = ran[i - 1]
      const gap = prev?.started_at && t.started_at && Date.parse(t.started_at) - Date.parse(prev.started_at) > GAP
      return <Fragment key={t.id}>
        {gap && <Divider right={day(t.started_at!)} />}
        {changed.has(t.id) && <Divider center={<Text as="span">Changed to {modelIdLabel(changed.get(t.id)!.model, changed.get(t.id)!.provider)}</Text>} />}
        {instead?.(t) ?? <TurnBlock turn={t} {...actions} superseded={i < ran.length - 1} />}
      </Fragment>
    })}
    {!!(queued.length + waiting.length) && <>
      <Divider dashed left={<Text {...LABEL} color="info.solid">Up next · {queued.length + waiting.length} waiting</Text>}
        right={wait ?? 'They run when the current task finishes'} />
      {queued.map(t => <Flex key={t.id} direction="column" gap="18px" id={`agent-turn-${t.id}`}>
        <UserMessage turn={t} onTrigger={actions.onTrigger} />
        <Reply><Flex align="center" gap="10px" fontSize="12.5px" color="fg.muted">
          <StatusChip tone="queued">queued</StatusChip>
          <Text>{wait ?? 'Starts after the current task'}</Text>
          {!actions.readOnly && <Button ml="auto" size="sm" variant="ghost" onClick={() => actions.onCancel(t.id)}><X size={13} />Remove</Button>}
        </Flex></Reply>
      </Flex>)}
      {!!waiting.length && <Flex direction="column" gap="18px">
        {waiting.map(m => <Flex key={m.id} direction="column" align="flex-end" gap="2px" alignSelf="flex-end" maxW="72%">
          <Bubble text={m.text} />
          {!actions.readOnly && onTakeBack && <Button size="sm" variant="ghost" h="auto" py="2px" fontSize="12px" color="fg.muted"
            onClick={() => onTakeBack(m.id)}><X size={12} />Take back</Button>}
        </Flex>)}
        <Reply><Flex align="center" gap="10px" fontSize="12.5px" color="fg.muted">
          <StatusChip tone="queued">waiting</StatusChip>
          <Text>{waiting.length > 1 ? 'Answered together when the current task finishes' : 'Starts after the current task'}</Text>
        </Flex></Reply>
      </Flex>}
    </>}
    {next && <Box role="status"><Divider center={<Text as="span">Changed to {modelIdLabel(next.model, next.provider)}</Text>} /></Box>}
    <Box ref={end} />
  </Flex>
}
