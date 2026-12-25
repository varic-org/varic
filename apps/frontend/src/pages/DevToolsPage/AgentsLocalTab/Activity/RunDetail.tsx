// One run, read top to bottom: what it was asked (Input), every step, any approval it waits on or
// how it failed (Retry / Try another model / Copy log), what it answered (Output), and what it used.
import { useEffect, useRef } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import type { ReactNode } from 'react'
import { ChevronLeft, MessageSquare } from '@varic/ui/icons'
import type { AgentTurn, LocalAgent } from '../../../../services/agentsLocalTypes'
import { NEEDS_APPROVAL } from '../runRows'
import type { RunRow } from '../runRows'
import { elapsed, pairSteps } from '../turnPresentation'
import { isActive } from '../turnPolling'
import { useTurnSteps } from '../useTurnSteps'
import { StepRow } from '../StepRow'
import { ApprovalCards } from '../ApprovalCards'
import { TurnFailure } from '../TurnFailure'
import { CopyButton } from '../CopyButton'
import { AnswerMarkdown } from '../../ChatTab/AnswerMarkdown'
import { stamp } from '../triggerPresentation'
import { compact, cost } from '../UsageView/format'
import { modelIdLabel } from '../../../../components/ModelPicker/gateway'
import { StatusChip, StopButton } from '../threadParts'
import { HiddenNote } from '../../../../components/HiddenNote'
import { hiddenSentence, isHidden } from '../../../../utils/connectionAccess'

const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.muted' } as const
const WELL = { bg: 'bg.subtle', borderRadius: '10px', px: '14px', py: '12px', fontSize: '14px', lineHeight: '1.55' } as const

function Part({ label, children }: { label: string; children: ReactNode }) {
  return <Box as="section" aria-label={label}><Text {...LABEL} mb="8px">{label}</Text>{children}</Box>
}

interface RunDetailProps {
  agent: LocalAgent
  turn: AgentTurn
  row: RunRow
  onBack: () => void
  onChat: (session: number) => void
  onSettled: () => void
  onCancel: (id: number) => Promise<unknown> | void
  onRetry: (id: number) => Promise<unknown> | void
  onRetryWith: (turn: AgentTurn, model: string) => Promise<unknown> | void
  onTrigger: (id: number) => void
}

export function RunDetail({ agent, turn, row, onBack, onChat, onSettled, onCancel, onRetry, onRetryWith }: RunDetailProps) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [turn.id])
  const { turn: settled, steps, live, error, hiddenBy } = useTurnSteps(turn.id, () => { if (isActive(turn.status)) onSettled() })
  const current = settled ?? turn
  const active = isActive(current.status)
  const shut = isHidden(current) ? current.hidden_by! : hiddenBy
  const work = pairSteps(steps, current.final_text)
  const tone = row.status === 'failed' ? 'failed' : row.status === 'queued' ? 'queued' : row.status === 'running' ? 'working' : row.status === 'cancelled' ? 'stopped' : 'done'
  const model = current.usage?.model || current.settings?.model
  const modelName = model ? modelIdLabel(model, current.settings?.provider) : ''
  const meta = [`Started by ${row.by}`, stamp(row.started_at), elapsed(row.started_at, row.ended_at), modelName].filter(Boolean).join(' · ')
  const costs: [string, string][] = [...(modelName ? [['Model', modelName] as [string, string]] : []),
    ['Tokens in', row.input === null ? '—' : compact(row.input)],
    ...(row.cachedPct !== null ? [['Cached', `${row.cachedPct}%`] as [string, string]] : []),
    ['Tokens out', row.output === null ? '—' : compact(row.output)], ['Cost', cost(row.cost)]]
  const answer = active ? live : current.final_text
  return <Flex direction="column" gap="22px" maxW="820px">
    <Box>
      <Button variant="ghost" size="sm" h="auto" px="0" gap="2px" color="fg.muted" fontWeight={500} fontSize="13px" bg="transparent"
        _hover={{ bg: 'transparent', color: 'fg.default' }} onClick={onBack}><ChevronLeft size={16} />All runs</Button>
      <Flex align="center" gap="10px" mt="10px">
        <Text as="h2" ref={heading} tabIndex={-1} outline="none" fontSize="20px" fontWeight={600} letterSpacing="-0.01em" flex="1" minW="0" truncate title={row.outcome}>{row.outcome}</Text>
        <StatusChip tone={row.outcome === NEEDS_APPROVAL ? 'waiting' : tone}>{row.outcome === NEEDS_APPROVAL ? NEEDS_APPROVAL : tone === 'working' ? 'Working' : tone.charAt(0).toUpperCase() + tone.slice(1)}</StatusChip>
        {active && <StopButton stopping={!!(current.stopping || turn.stopping)} onStop={() => onCancel(current.id)} />}
        <Button size="sm" variant="outline" onClick={() => onChat(turn.session)}><MessageSquare size={14} />Open chat</Button>
      </Flex>
      <Text fontSize="12.5px" color="fg.muted" mt="6px">{meta}</Text>
    </Box>
    <Part label="Input"><Box {...WELL} whiteSpace="pre-wrap">{current.prompt}</Box></Part>
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    {work.length > 0 && <Part label={`Steps · ${work.length}`}>
      <Flex direction="column" gap="1px">{work.map(({ step, result, next }) => <StepRow key={step.id} step={step} result={result} next={next} working={active} />)}</Flex>
    </Part>}
    <ApprovalCards steps={steps} active={active} />
    {shut.length > 0 && <Part label="Output">
      <HiddenNote sentence={hiddenSentence(shut, active && current.waiting ? 'waiting' : 'reply')} live={active} />
      {current.status === 'failed' && <Button size="sm" variant="outline" mt="8px" onClick={() => onRetry(current.id)}>Retry</Button>}
    </Part>}
    {current.status === 'failed' && !shut.length && <TurnFailure agent={agent} turn={current} steps={steps} onRetry={() => onRetry(current.id)} onRetryWith={m => onRetryWith(current, m)} />}
    {answer && <Part label="Output">
      <Box {...WELL} aria-live={active ? 'polite' : undefined}><AnswerMarkdown>{answer}</AnswerMarkdown></Box>
      {!active && <Flex mt="6px" color="fg.muted"><CopyButton text={answer} label="Copy answer" /></Flex>}
    </Part>}
    {!active && row.status !== 'queued' && <Part label="Model and cost">
      <Flex gap="28px" wrap="wrap">
        {costs.map(([label, value]) => <Flex key={label} direction="column" gap="2px">
          <Text fontSize="15px" fontWeight={600} fontVariantNumeric="tabular-nums">{value}</Text>
          <Text fontSize="12px" color="fg.muted">{label}</Text></Flex>)}
      </Flex>
      {row.costTip && <Text mt="8px" fontSize="12.5px" color="fg.muted">{row.costTip}</Text>}
    </Part>}
  </Flex>
}
