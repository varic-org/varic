import { useRef } from 'react'
import { Box, Button, Flex, Modal, ModalBody, ModalFooter, ModalHeader, ModalTitle, Switch, Text } from '@varic/ui'
import { CircleCheck, X } from '@varic/ui/icons'
import { PulseDot } from './BoxPicker'
import { InstallCommand } from './InstallCommand'
import { reinstallIntro } from './onboardingState'
import type { PendingServer } from './useAddServer'

export function AddServerModal({ open, pending, projectName, reinstall, onCopy, onNewCommand, onAssign, onCancel, onClose }: {
  open: boolean
  /** The box being reinstalled (Settings › Box › Reinstall): same command, same box, nothing to assign. */
  reinstall?: string
  pending: PendingServer | null
  /** The project the new box may be assigned to; absent when a box is added to the
   *  workspace alone (Boxes), where there is nothing to assign. */
  projectName?: string
  onCopy: () => void
  onNewCommand: () => void
  onAssign: (on: boolean) => void
  onCancel: () => void
  onClose: () => void
}) {
  const bodyRef = useRef<HTMLDivElement>(null)
  const connected = pending?.connected
  const title = reinstall ? `Reinstall ${reinstall}` : 'Add a new worker'
  return (
    <Modal open={open} onOpenChange={o => { if (!o) onClose() }} size="md" aria-label={title}
      initialFocusEl={() => bodyRef.current}>
      <ModalHeader display="flex" alignItems="center" gap="12px">
        <ModalTitle flex="1" fontWeight={400} lineHeight="normal" m="0">{title}</ModalTitle>
        <Button variant="plain" onClick={onClose} aria-label="Close" color="fg.muted" display="flex"
          _hover={{ color: 'fg.default' }}>
          <X size={16} />
        </Button>
      </ModalHeader>
      {/* Focus lands on the dialog's body, not on a control: × lit with a ring on open reads as
          a pressed button, and Tab still reaches every control from here. */}
      <ModalBody fontSize="14px" lineHeight="1.5">
        <Box ref={bodyRef} tabIndex={-1} outline="none">
        <Text fontSize="13px" color="fg.muted" mb="12px">
          {reinstall
            ? reinstallIntro(reinstall)
            : 'Run this once on the server you want varic to work on. It installs a small background service and links it to this workspace.'}
        </Text>
        <InstallCommand pending={pending} onCopy={onCopy} onNewCommand={onNewCommand} />
        {!pending?.error && (
          <>
            {connected ? (
              <Flex role="status" align="center" gap="10px" px="12px" py="10px" borderRadius="md" border="1px solid"
                borderColor="success.solid" bg="success.subtle" fontSize="13px">
                <Box as="span" color="success.solid" display="flex"><CircleCheck size={16} /></Box>
                <Text as="span" fontSize="13px"><Text as="span" fontSize="inherit" fontWeight={600}>{connected.name} {reinstall ? 'reinstalled' : 'connected'}</Text>{connected.os ? ` · ${connected.os}` : ''}</Text>
              </Flex>
            ) : (
              <Flex role="status" align="center" gap="10px" px="12px" py="10px" borderRadius="md" border="1px solid"
                borderColor="border.default" fontSize="13px">
                <PulseDot />
                <Text as="span" fontSize="13px">{reinstall ? `Waiting for ${reinstall} to reconnect…` : 'Waiting for your worker…'}</Text>
              </Flex>
            )}
            {!reinstall && projectName && <Switch checked={!!pending?.assign} disabled={!!connected} onChange={onAssign} mt="16px" fontSize="13px"
              // Once connected the choice has been made, so it stays legible rather than greyed.
              _disabled={{ opacity: 1, cursor: 'default' }}>
              Use this worker for {projectName}
            </Switch>}
          </>
        )}
        </Box>
      </ModalBody>
      <ModalFooter>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button variant="solid" onClick={onClose}>Done</Button>
      </ModalFooter>
    </Modal>
  )
}
