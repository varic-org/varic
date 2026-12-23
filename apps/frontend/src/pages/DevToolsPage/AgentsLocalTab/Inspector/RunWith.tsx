// "Run with…": a person starts a webhook trigger's run by hand. One box per field its prompt
// takes; what is typed fills the prompt, and the run opens in its chat.
import { useState } from 'react'
import { Box, Button, Flex, Input, Modal, ModalBody, ModalFooter, ModalHeader, ModalTitle, Text } from '@varic/ui'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../../services/agentsTriggerService'
import { extractError } from '../../../../utils/apiError'
import { fieldLabel } from '../triggerPresentation'
import { SMALL } from './parts'

interface RunWithProps {
  trigger: AgentTrigger
  onClose: () => void
  onRun: (agentId: number, turnId: number) => void
}

export function RunWith({ trigger, onClose, onRun }: RunWithProps) {
  const fields = trigger.fields ?? []
  const [inputs, setInputs] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const filled = fields.some(f => inputs[f]?.trim())
  const run = async () => {
    if (!filled || busy) return
    setBusy(true); setError('')
    try {
      const started = await service.runWith(trigger.id, inputs)
      onRun(trigger.agent_id, started.turn_id)
      onClose()
    } catch (err) { setError(extractError(err, 'Could not start the run.')) } finally { setBusy(false) }
  }
  return <Modal open onOpenChange={o => { if (!o) onClose() }} size="sm">
    <ModalHeader><ModalTitle>Run {trigger.agent_name} with…</ModalTitle></ModalHeader>
    <ModalBody>
      <Flex direction="column" gap="10px">
        <Text {...SMALL}>What you type fills this trigger’s prompt. A box left empty stays empty in it.</Text>
        {fields.map((f, i) => <Box as="label" key={f}>
          <Text fontSize="12.5px" fontWeight={500} mb="4px">{fieldLabel(f)}</Text>
          <Input size="sm" fontSize="13px" bg="bg.canvas" autoFocus={i === 0} value={inputs[f] ?? ''}
            onChange={e => setInputs(v => ({ ...v, [f]: e.target.value }))} onKeyDown={e => { if (e.key === 'Enter') void run() }} />
        </Box>)}
        {error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
      </Flex>
    </ModalBody>
    <ModalFooter>
      <Button variant="ghost" onClick={onClose}>Cancel</Button>
      <Button disabled={!filled || busy} onClick={() => void run()}>Run</Button>
    </ModalFooter>
  </Modal>
}
