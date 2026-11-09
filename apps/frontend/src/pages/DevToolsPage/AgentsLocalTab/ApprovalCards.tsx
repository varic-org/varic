import { useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Shield } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentStep } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'

// `once`: codex asked for more access than its sandbox gives. That card asks every time, so a rule
// could not answer it.
type Ask = { id: string; text: string; full?: string; why?: string; detail?: string; once?: boolean }

export function pendingApprovals(steps: AgentStep[]): Ask[] {
  const answered = new Set(steps.filter(s => s.kind === 'approval_result').map(s => (s.payload as { id: string }).id))
  return steps.filter(s => s.kind === 'approval').map(s => s.payload as Ask).filter(a => !answered.has(a.id))
}

export function ApprovalCards({ steps, active }: { steps: AgentStep[]; active: boolean }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [whole, setWhole] = useState<string[]>([])
  const asks = active ? pendingApprovals(steps) : []
  if (!asks.length) return null
  const answer = (id: string, decision: 'allow' | 'deny', always = false) => {
    setBusy(id)
    setError('')
    service.answerApproval(id, decision, always).catch(e => setError(extractError(e, 'Could not send the answer.'))).finally(() => setBusy(''))
  }
  return <Flex direction="column" gap="8px">
    {asks.map(a => <Box key={a.id} p="12px 14px" borderWidth="1px" borderColor="warning.solid/40" bg="warning.subtle" borderRadius="10px" role="alertdialog">
      <Flex align="center" gap="8px" fontSize="13.5px" fontWeight={600}><Shield size={15} />Needs your approval{a.why && <Text as="span" fontWeight={400} color="fg.muted">· {a.why}</Text>}</Flex>
      {a.detail && <Text mt="6px" fontSize="12.5px" color="fg.muted">{a.detail}</Text>}
      <Box as="pre" m="8px 0" p="8px 10px" bg="bg.canvas" borderRadius="8px" fontFamily="mono" fontSize="12.5px" whiteSpace="pre-wrap" overflowWrap="anywhere">{whole.includes(a.id) ? a.full : a.text}</Box>
      {a.full && <Button size="sm" variant="ghost" mb="8px" onClick={() => setWhole(w => w.includes(a.id) ? w.filter(x => x !== a.id) : [...w, a.id])}>{whole.includes(a.id) ? 'Show the start only' : 'Show all of it'}</Button>}
      <Flex gap="6px" align="center">
        <Button size="sm" disabled={!!busy} onClick={() => answer(a.id, 'allow')}>Allow</Button>
        <Button size="sm" variant="outline" disabled={!!busy} onClick={() => answer(a.id, 'deny')}>Deny</Button>
        {!a.once && <Button size="sm" variant="ghost" disabled={!!busy} onClick={() => answer(a.id, 'allow', true)}>Always allow this</Button>}
        {error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
      </Flex>
    </Box>)}
  </Flex>
}
