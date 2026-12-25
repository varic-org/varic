import { useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Shield } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentStep } from '../../../services/agentsLocalTypes'
import { extractError, statusOf } from '../../../utils/apiError'
import { HIDDEN } from '../../../utils/connectionAccess'
import { alwaysWords, askWords, exactText } from './approvalWords'
import { pendingApprovals } from './turnPresentation'

export { pendingApprovals }

export function ApprovalCards({ steps, active }: { steps: AgentStep[]; active: boolean }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [whole, setWhole] = useState<string[]>([])
  // Answered here, not yet picked up by the run: the card says so until the run moves on.
  const [sent, setSent] = useState<Record<string, 'allow' | 'deny'>>({})
  const asks = active ? pendingApprovals(steps) : []
  if (!asks.length) return null
  const answer = (id: string, decision: 'allow' | 'deny', always = false) => {
    setBusy(id)
    setError('')
    service.answerApproval(id, decision, always).then(() => setSent(v => ({ ...v, [id]: decision })))
      .catch(e => setError(statusOf(e) === 404 ? HIDDEN.approvalGone : extractError(e, 'Could not send the answer.')))
      .finally(() => setBusy(''))
  }
  return <Flex direction="column" gap="8px">
    {asks.map(a => { const said = askWords(a.tool, a.text, a.why); return <Box key={a.id} p="12px 14px" borderWidth="1px" borderColor="warning.solid/40" bg="warning.subtle" color="fg.default" borderRadius="10px"
      role="alertdialog" aria-labelledby={`ask-${a.id}`} aria-describedby={`ask-why-${a.id}`}>
      <Flex align="center" gap="8px" fontSize="14px" fontWeight={600}><Shield size={15} /><Text as="span" id={`ask-${a.id}`}>{said.question}</Text></Flex>
      <Text id={`ask-why-${a.id}`} mt="4px" fontSize="12.5px" color="fg.muted">{said.reason}</Text>
      {a.detail && <Text mt="6px" fontSize="12.5px" color="fg.muted">{a.detail}</Text>}
      <Text mt="8px" fontSize="11.5px" color="fg.muted">{said.caption}</Text>
      <Box as="pre" aria-label={said.caption} m="2px 0 8px" p="8px 10px" maxH={whole.includes(a.id) ? undefined : '96px'} overflowY="auto" bg="bg.canvas" color="fg.default" borderRadius="8px" fontFamily="mono" fontSize="12px" whiteSpace="pre-wrap" overflowWrap="anywhere">{exactText(whole.includes(a.id) && a.full ? a.full : a.text)}</Box>
      {(a.full || a.text.length > 320 || a.text.split('\n').length > 5) && <Button size="sm" variant="ghost" mb="8px" onClick={() => setWhole(w => w.includes(a.id) ? w.filter(x => x !== a.id) : [...w, a.id])}>{whole.includes(a.id) ? 'Show the start only' : 'Show all of it'}</Button>}
      {sent[a.id] ? <Text role="status" fontSize="12.5px" fontWeight={500} color="fg.muted">{sent[a.id] === 'allow' ? 'Allowed. Carrying on…' : 'Not allowed. Telling the AI…'}</Text>
      : <Flex gap="6px" align="center">
        <Button size="sm" disabled={!!busy} onClick={() => answer(a.id, 'allow')}>{busy === a.id ? 'Sending…' : 'Allow'}</Button>
        <Button size="sm" variant="outline" disabled={!!busy} onClick={() => answer(a.id, 'deny')}>Don’t allow</Button>
        {!a.once && <Button size="sm" variant="ghost" disabled={!!busy} onClick={() => answer(a.id, 'allow', true)}>{alwaysWords(a.kinds)}</Button>}
        {error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
      </Flex>}
    </Box> })}
  </Flex>
}
