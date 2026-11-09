// A destructive change asked once, in the middle of the screen: the question as the title, one
// sentence of what happens next, and Cancel beside the action in the footer. Esc and the
// backdrop cancel; nothing happens until the action is pressed. A refusal stays in the dialog.
import type { ReactNode } from 'react'
import { Button, Flex, Modal, Text } from '@varic/ui'

export interface ConfirmDialogProps {
  title: string
  /** Whose it is (a `HolderBadge`), beside the title. */
  badge?: ReactNode
  /** What happens next, in one sentence ('' for nothing to add). */
  consequence?: ReactNode
  /** The destructive action's words ("Remove", "Disconnect", "Sign out"). */
  action: string
  busy?: boolean
  error?: string
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({ title, badge, consequence, action, busy, error, onConfirm, onCancel }: ConfirmDialogProps) {
  return (
    <Modal open size="sm" aria-label={title} onOpenChange={o => { if (!o && !busy) onCancel() }}>
      <Modal.Header><Flex direction="column" align="flex-start" gap="8px">{badge}<Modal.Title>{title}</Modal.Title></Flex></Modal.Header>
      <Modal.Body>
        {consequence && <Text fontSize="14px">{consequence}</Text>}
        {error && <Text role="alert" mt="8px" fontSize="13px" color="danger.solid">{error}</Text>}
      </Modal.Body>
      <Modal.Footer>
        <Button variant="outline" onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="danger" onClick={onConfirm} disabled={busy}>{busy ? 'Working…' : action}</Button>
      </Modal.Footer>
    </Modal>
  )
}
