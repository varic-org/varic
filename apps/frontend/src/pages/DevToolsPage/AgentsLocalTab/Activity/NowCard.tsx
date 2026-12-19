// What it is doing right now: the run in progress, its latest steps, any approval it waits on.
import { useEffect, useRef, useState } from 'react'
import { Button, Flex, Text } from '@varic/ui'
import { NEEDS_APPROVAL } from '../runRows'
import type { RunRow } from '../runRows'
import { useTurnSteps } from '../useTurnSteps'
import { elapsed, pairSteps } from '../turnPresentation'
import { StepRow } from '../StepRow'
import { ApprovalCards } from '../ApprovalCards'
import { StatusChip, StopButton } from '../threadParts'
import { nowLine } from '../homeRows'

const SHOWN = 4
/** The newest step is said at most this often, so a busy run doesn't flood a screen reader. */
const SAY_EVERY = 5000

interface NowCardProps { run: RunRow; onOpen: () => void; onStop: () => Promise<unknown> | void; onSettled: () => void }

export function NowCard({ run, onOpen, onStop, onSettled }: NowCardProps) {
  const { steps, error } = useTurnSteps(run.id, onSettled)
  const work = pairSteps(steps, '')
  const line = nowLine(steps)
  const [said, setSaid] = useState('')
  const last = useRef(0)
  useEffect(() => {
    const wait = Math.max(0, last.current + SAY_EVERY - Date.now())
    const timer = window.setTimeout(() => { last.current = Date.now(); setSaid(line) }, wait)
    return () => window.clearTimeout(timer)
  }, [line])
  return <Flex as="section" aria-label="Now" direction="column" gap="10px" p="14px 16px" borderWidth="1px" borderColor="border.default"
    borderRadius="10px" bg="bg.surface">
    <Flex align="center" gap="10px" wrap="wrap">
      <Text fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">Now</Text>
      {run.outcome === NEEDS_APPROVAL ? <StatusChip tone="waiting">{NEEDS_APPROVAL}</StatusChip>
        : <StatusChip tone={run.status === 'queued' ? 'queued' : 'working'}>{run.status === 'queued' ? 'Queued' : 'Working'}</StatusChip>}
      <Text fontSize="13px" truncate>Started by {run.by}{run.started_at && <Text as="span" fontSize="12.5px" color="fg.muted"> · {elapsed(run.started_at)}</Text>}</Text>
      <Flex ml="auto" gap="6px">
        <Button size="sm" variant="ghost" color="fg.muted" onClick={onOpen}>Open run</Button>
        <StopButton stopping={run.stopping} onStop={onStop} />
      </Flex>
    </Flex>
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    {work.length > 0 && <Flex direction="column" gap="1px">
      {work.slice(-SHOWN).map(({ step, result, next }) => <StepRow key={step.id} step={step} result={result} next={next} working />)}
    </Flex>}
    <ApprovalCards steps={steps} active />
    <Text srOnly role="status">{said}</Text>
  </Flex>
}
