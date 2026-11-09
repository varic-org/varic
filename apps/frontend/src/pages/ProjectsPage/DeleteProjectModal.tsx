import { Box, Text, Button, Modal } from '@varic/ui'
import type { AgentsChoice, DeleteKind, Removal } from '../../utils/cloudProjects'

interface DeleteProjectModalProps {
  /** The project being asked about, or null when the dialog is closed. */
  target: { name: string; kind: DeleteKind } | null
  deleting: boolean
  /** The server's ask: the project has agents, and they go with it or stay without it. */
  agents?: Removal | null
  onCancel: () => void
  onConfirm: (agents?: AgentsChoice) => void
}

export function DeleteProjectModal({ target, deleting, agents, onCancel, onConfirm }: DeleteProjectModalProps) {
  const name = target?.name ?? ''
  const webLocal = target?.kind === 'webLocal'
  return (
    <Modal
      open={target !== null}
      onOpenChange={(open) => { if (!open) onCancel() }}
      size="sm"
      aria-label={webLocal ? 'Remove project from varic.ai' : 'Delete project'}
    >
      <Modal.Header>
        <Modal.Title>{webLocal ? 'Remove from varic.ai?' : 'Delete project?'}</Modal.Title>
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
        ) : webLocal ? (
          <>
            <Text textStyle="bodySmall" color="fg.muted">
              This removes "{name}" from varic.ai — the extension stops sending
              builds to it and its claimed origins are released. The project and its
              code on your desktop are untouched.
            </Text>
            <Text textStyle="caption" color="fg.muted" mt="8px">
              If it still exists in your desktop app, it will register again
              automatically the next time the app runs.
            </Text>
          </>
        ) : target?.kind === 'cloud' ? (
          // What the hosted DELETE does (services/backend/devtools/api/projects.py
          // `delete_project`): the project leaves every surface for everyone at once, running
          // work is asked to stop, and each box holding a copy of its code removes it. The box
          // is the workspace's and is not touched.
          <>
            <Text textStyle="bodySmall" color="fg.muted">
              This deletes "{name}" from your Varic server for everyone it is shared with,
              along with its workstreams and tickets. This action cannot be undone.
            </Text>
            <Text textStyle="caption" color="fg.muted" mt="8px">
              Work that is running is told to stop, and a worker that holds a copy of its code
              removes it — the worker itself stays. Nothing on this computer is
              touched.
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
            {webLocal
              ? (deleting ? 'Removing…' : 'Remove')
              : (deleting ? 'Deleting...' : 'Delete')}
          </Button>
        )}
      </Modal.Footer>
    </Modal>
  )
}
