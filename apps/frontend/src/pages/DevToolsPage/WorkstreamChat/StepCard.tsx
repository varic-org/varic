import { useState } from 'react'
import { Button, Flex, Text } from '@varic/ui'
import { FileDiff, History } from '@varic/ui/icons'
import type { AgentTurn } from '../../../services/agentsLocalTypes'
import { filesLabel } from './steps'

const SHOWN = 4

export function Counts({ additions = 0, deletions = 0 }: { additions?: number; deletions?: number }) {
  return <Flex as="span" gap="6px" flexShrink={0} fontFamily="mono" fontSize="12px" fontWeight={600}
    aria-label={`${additions} lines added, ${deletions} lines removed`}>
    <Text as="span" color="success.solid">+{additions}</Text>
    <Text as="span" color="danger.solid">&minus;{deletions}</Text>
  </Flex>
}

interface StepCardProps {
  turn: AgentTurn
  /** Why it cannot be undone now ('' = it can). */
  wait: string
  /** Its undo is under way. */
  reverting: boolean
  /** Shows the step's diff, on `path` when a file was picked. */
  onOpen: (turn: AgentTurn, path?: string) => void
  onRevert: (turn: AgentTurn) => void
}

/** What one reply changed: its files, their diff, and the way to undo it. */
export function StepCard({ turn, wait, reverting, onOpen, onRevert }: StepCardProps) {
  const [asking, setAsking] = useState(false)
  const step = turn.checkpoint
  const files = step?.files ?? []
  if (!files.length) return null
  const reverted = step?.reverted_by != null
  return <Flex direction="column" gap="8px" p="10px 12px" borderWidth="1px" borderColor="border.default" borderRadius="10px"
    bg={reverted ? 'transparent' : 'bg.surface'} aria-label={`Step: ${filesLabel(files.length)}`} role="group">
    <Flex align="center" gap="10px" fontSize="13px" color={reverted ? 'fg.muted' : 'fg.default'}>
      <Flex as="span" color="fg.muted"><FileDiff size={14} /></Flex>
      <Text fontWeight={600} textDecoration={reverted ? 'line-through' : undefined}>{filesLabel(files.length)}</Text>
      <Counts additions={step?.additions} deletions={step?.deletions} />
      {reverted && <Text as="span" px="7px" py="1px" borderRadius="full" bg="bg.hover" fontSize="11px" fontWeight={600} color="fg.muted">Reverted</Text>}
      <Flex ml="auto" gap="4px" flexShrink={0}>
        <Button size="sm" variant="ghost" onClick={() => onOpen(turn)}>View diff</Button>
        {!reverted && !asking && <Button size="sm" variant="ghost" loading={reverting} loadingText="Reverting…" disabled={!!wait}
          title={wait || 'Undo what this step changed'} onClick={() => setAsking(true)}><History size={13} />Revert</Button>}
      </Flex>
    </Flex>
    <Flex gap="4px 12px" wrap="wrap" fontFamily="mono" fontSize="12px">
      {files.slice(0, SHOWN).map(f => <Button key={f.path} variant="link" size="sm" h="auto" minW="0" maxW="100%" fontFamily="mono" fontSize="12px"
        color={reverted ? 'fg.muted' : 'fg.default'} title={`Show the diff of ${f.path}`} onClick={() => onOpen(turn, f.path)}>
        <Text as="span" truncate>{f.path}</Text></Button>)}
      {files.length > SHOWN && <Text color="fg.muted">+{files.length - SHOWN} more</Text>}
    </Flex>
    {asking && <Flex align="center" gap="8px" fontSize="13px" wrap="wrap">
      <Text flex="1" minW="200px">Undo this step&rsquo;s changes? Later steps stay.</Text>
      <Button size="sm" variant="outline" disabled={!!wait} title={wait || undefined} onClick={() => { setAsking(false); onRevert(turn) }}>Revert</Button>
      <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
    </Flex>}
  </Flex>
}

/** A revert, in place of a message and its answer: `of` is the step it undid. */
export function RevertRow({ turn, of }: { turn: AgentTurn; of?: AgentTurn }) {
  const files = turn.checkpoint?.files?.length ?? 0
  return <Flex id={`agent-turn-${turn.id}`} align="center" gap="8px" pl="16px" fontSize="12.5px" color="fg.muted" role="status">
    <History size={13} />
    <Text truncate>Reverted step{of?.prompt ? <>: <Text as="span" color="fg.default">{of.prompt}</Text></> : ''}</Text>
    {files > 0 && <Text flexShrink={0}>· {filesLabel(files)}</Text>}
  </Flex>
}
