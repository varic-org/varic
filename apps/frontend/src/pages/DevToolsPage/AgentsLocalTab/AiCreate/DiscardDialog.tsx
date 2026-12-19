// Cancel on a setup somebody worked on: asks before that work goes.
import { useRef } from 'react'
import { Button, Modal, ModalBody, ModalFooter, ModalHeader, ModalTitle, Text } from '@varic/ui'
import type { LocalAgent } from '../../../../services/agentsLocalTypes'

interface DiscardDialogProps {
  /** The agent whose setup is cancelled; null: closed. */
  agent: LocalAgent | null
  onKeep: () => void
  onDiscard: (agent: LocalAgent) => void
}

export function DiscardDialog({ agent, onKeep, onDiscard }: DiscardDialogProps) {
  const keep = useRef<HTMLButtonElement>(null)
  return <Modal open={!!agent} onOpenChange={o => { if (!o) onKeep() }} size="sm" initialFocusEl={() => keep.current}>
    {agent && <>
      <ModalHeader><ModalTitle>{agent.template ? 'Discard your changes?' : 'Discard this new agent?'}</ModalTitle></ModalHeader>
      <ModalBody><Text fontSize="13.5px" color="fg.muted">{agent.template
        ? 'What you typed and the Create via AI chat are lost. The agent and its saved settings stay.'
        : 'The agent is deleted, with its settings, what you typed and the Create via AI chat.'}</Text></ModalBody>
      <ModalFooter>
        <Button ref={keep} variant="ghost" onClick={onKeep}>Keep it</Button>
        <Button variant="danger" onClick={() => onDiscard(agent)}>Discard</Button>
      </ModalFooter>
    </>}
  </Modal>
}
