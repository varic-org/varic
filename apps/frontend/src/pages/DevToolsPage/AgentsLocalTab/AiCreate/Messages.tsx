// The conversation: the person's lines on the right, the AI's flat text, and under its latest reply
// the questions, what to connect and the proposed setup.
import { Box, Button, Flex, Text } from '@varic/ui'
import { RefreshCw } from '@varic/ui/icons'
import type { AgentScope, LocalAgent } from '../../../../services/agentsLocalTypes'
import { AnswerMarkdown } from '../../ChatTab/AnswerMarkdown'
import { AnswersFoldBack } from '../../ChatTab/AnswersFoldBack'
import { QuestionsBlock } from '../../ChatTab/QuestionsBlock'
import type { Picker } from '../../ChatTab/QuestionsBlock'
import { composeAnswersFence, decodeAnswersFence } from '../../ChatTab/helpers'
import type { QuestionKind } from '../../ChatTab/helpers'
import { foldBackRows } from '../../ChatTab/messages'
import type { AgentDraft, DraftTrigger } from '../../../../services/agentsDraftService'
import { Spinner } from '../threadParts'
import type { Runs } from '../agentScope'
import { placed, placeTriggers, toQuestions } from './applyDraft'
import { cardRows } from './cardRows'
import { ChannelPick } from './ChannelPick'
import { DraftCard } from './DraftCard'
import { NeedsCard } from './NeedsCard'
import { RepoPick } from './RepoPick'
import type { AiCreateChat } from './useAiCreate'

interface MessagesProps {
  chat: AiCreateChat
  scope: AgentScope
  runs: Runs
  /** As it is now: what a draft's card compares with, and its repos a repos question opens with. */
  agent: LocalAgent
  /** The person has instructions of their own in the form. */
  typed: () => boolean
}

const forTrigger = (t: DraftTrigger) => t.kind === 'watch' ? 'Channel to watch' : t.kind === 'match' ? `Channel for messages with ${(t.config.words ?? []).map(w => `“${w}”`).join(', ')}` : 'Channel for @mentions'

export function Messages({ chat, scope, runs, agent, typed }: MessagesProps) {
  const repos = agent.repos ?? []
  const { messages, busy, error } = chat
  const last = messages.length - 1
  const lastDraft = messages.reduce((at, m, i) => m.role === 'assistant' && m.reply.draft ? i : at, -1)
  const connected = () => void chat.recheck()
  // Connected from anywhere in the chat, what each picker lists is read again.
  const latest = messages.reduce<string[]>((on, m) => m.role === 'assistant' ? m.reply.connected : on, [])
  const pickers: Partial<Record<QuestionKind, Picker>> = {
    repos: (question, choice, onChoice) => <RepoPick key={`${latest.includes('github')}`} question={question} choice={choice} onChoice={onChoice} scope={scope} runs={runs} onConnected={connected} />,
    channel: (q, choice, onChoice) => <ChannelPick key={`${latest.includes('slack')}`} scope={scope} runs={runs} onConnected={connected}
      rows={[{ key: q.id, ...(choice.kind === 'channel' && { id: choice.id, name: choice.name }) }]}
      onPick={(_, c) => onChoice(c.id ? { kind: 'channel', ...c } : { kind: 'none' })} />,
  }
  /** The card's channel picker: each Slack trigger without one, and once applied only those not added yet. */
  const channelsOf = (draft: AgentDraft, index: number) => {
    const rows = placeTriggers(draft, chat.channels).flatMap(({ key, trigger }) => key && !(chat.applied === index && trigger.config.channel_id) ? [{ key, trigger }] : [])
    return rows.length > 0 && <ChannelPick key={`${latest.includes('slack')}`} scope={scope} runs={runs} disabled={chat.applying || (chat.applied === index && !chat.triggers)} onConnected={connected}
      rows={rows.map(({ key, trigger }) => ({ key, label: forTrigger(trigger), id: trigger.config.channel_id, name: trigger.config.channel_name }))}
      onPick={(key, c) => { const row = rows.find(r => r.key === key); if (row) void chat.pickChannel(index, key, row.trigger, c) }} />
  }
  return <Flex direction="column" gap="16px">
    {messages.map((m, i) => {
      const before = messages[i - 1]
      const given = m.role === 'user' ? decodeAnswersFence(m.text) : null
      if (given) return <AnswersFoldBack key={i} rows={foldBackRows(toQuestions(before?.role === 'assistant' ? before.reply.questions ?? [] : []), given.answers)} />
      if (m.role === 'user') return m.hidden ? null
        : <Box key={i} alignSelf="flex-end" maxW="85%" bg="bg.subtle" borderRadius="10px" px="12px" py="8px" fontSize="14px"
          lineHeight="1.5" whiteSpace="pre-wrap" wordBreak="break-word">{m.shown}</Box>
      const { reply } = m
      const questions = i === last && reply.questions?.length ? toQuestions(reply.questions) : null
      return <Flex key={i} direction="column" gap="12px">
        {reply.text && <AnswerMarkdown>{reply.text}</AnswerMarkdown>}
        {questions && <QuestionsBlock questions={questions} disabled={busy} pickers={pickers}
          start={repos.length ? Object.fromEntries(questions.filter(q => q.kind === 'repos').map(q => [q.id, { kind: 'repos', repos }])) : undefined}
          onSubmit={a => chat.send(composeAnswersFence(a))} />}
        {i === last && reply.needs.length > 0 && <NeedsCard needs={reply.needs} scope={scope} runs={runs} disabled={busy || chat.checking} note={chat.checkNote}
          onCheck={() => void chat.recheck()} />}
        {i === last && !reply.draft && !questions && reply.problems.length > 0 && <Flex role="alert" align="center" gap="8px" wrap="wrap" fontSize="13px" color="danger.solid">
          <Text flex="1" minW="160px">{reply.problems.join(' ')}</Text>
          <Button size="sm" variant="ghost" disabled={busy} onClick={chat.retry}><RefreshCw size={14} />Try again</Button>
        </Flex>}
        {reply.draft && <DraftCard name={reply.draft.name?.trim() || agent.name} rows={cardRows(placed(reply.draft, chat.channels), agent, chat.triggers ?? [], chat.made)} ready={!!chat.triggers} problems={reply.problems} unmet={reply.needs.length > 0} replaced={i !== lastDraft}
          applied={chat.applied === i} applying={chat.applying} error={chat.outcome?.index === i ? chat.outcome.error : ''} typed={typed}
          channels={i === lastDraft ? channelsOf(reply.draft, i) : undefined}
          starts={!!reply.draft.triggers?.length} hooks={chat.outcome?.index === i ? chat.outcome.hooks : []}
          onApply={keep => void chat.apply(i, keep)} />}
      </Flex>
    })}
    {busy && <Flex align="center" gap="8px" fontSize="13px" color="fg.muted"><Spinner />Thinking…</Flex>}
    {error && <Flex role="alert" align="center" gap="8px" wrap="wrap" fontSize="13px" color="danger.solid">
      <Text flex="1" minW="160px">{error}</Text>
      <Button size="sm" variant="ghost" onClick={chat.retry}><RefreshCw size={14} />Try again</Button>
    </Flex>}
  </Flex>
}
