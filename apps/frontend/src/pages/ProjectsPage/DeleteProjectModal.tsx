import { Box, Text, Button, Modal } from '@varic/ui'
import type { AgentsChoice, Removal } from '../../utils/cloudProjects'

interface DeleteProjectModalProps {
  /** The project being asked about, or null when the dialog is closed. */
  target: { name: string } | null
  deleting: boolean
  /** The server's ask: the project has agents, and they go with it or stay without it. */
  agents?: Removal | null
  onCancel: () => void
  onConfirm: (agents?: AgentsChoice) => void
}

export function DeleteProjectModal({ target, deleting, agents, onCancel, onConfirm }: DeleteProjectModalProps) {
  const name = target?.name ?? ''
  return (
    <Modal
      open={target !== null}
      onOpenChange={(open) => { if (!open) onCancel() }}
      size="sm"
      aria-label="Delete project"
    >
      <Modal.Header>
        <Modal.Title>Delete project?</Modal.Title>
      </Modal.Header>
      <Modal.Body>
        {agents ? (
          // Its agents are the workspace's: they can go on without the project.
          <>
            <Text textStyle="bodySmall" color="fg.muted" role="status">{agents.sentence}</Text>
            {!!agents.agents?.length && (
              <Box as="ul" mt="8px" pl="20px" aria-label="Its agents">
                {agents.agents.map(name => <Text as="li" key={name} textStyle="bodySmall">{name}</Text>)}
              </Box>
            )}
            <Text textStyle="caption" color="fg.muted" mt="8px">
              Kept agents stay in the workspace and work in a folder of their own, with no project.
            </Text>
          </>
        ) : (
          <Text textStyle="bodySmall" color="fg.muted">
            Are you sure you want to delete "{name}"? This action cannot be undone.
          </Text>
        )}
      </Modal.Body>
      <Modal.Footer>
        <Button variant="outline" disabled={deleting} onClick={onCancel}>
          Cancel
        </Button>
        {agents ? (
          <>
            <Button variant="outline" disabled={deleting} onClick={() => onConfirm('detach')}>
              Keep agents
            </Button>
            <Button variant="danger" disabled={deleting} onClick={() => onConfirm('delete')}>
              {deleting ? 'Deleting...' : 'Delete agents too'}
            </Button>
          </>
        ) : (
          <Button variant="danger" disabled={deleting} onClick={() => onConfirm()}>
            {deleting ? 'Deleting...' : 'Delete'}
          </Button>
        )}
      </Modal.Footer>
    </Modal>
  )
}
