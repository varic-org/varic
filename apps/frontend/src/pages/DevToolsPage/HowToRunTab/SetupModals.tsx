import { useRef } from 'react'
import {
  Box, Button, Code, Flex, Modal, ModalBody, ModalCloseButton, ModalFooter, ModalHeader,
  ModalTitle, Text,
} from '@varic/ui'
import { recheckReplaced } from './setupCopy'
import type { SetupRecipe } from '../../../services/devtoolsService/setupTypes'

// The two sheets that stand between a person and something they cannot undo.
//
// Both of them obey one rule: NAME WHAT GOES. "This will replace your setup" and "remove
// related resources" are the two sentences people press through without reading, because
// neither one tells them what they are about to lose. A list of real things — seven
// recorded steps, a worktree at this path, two containers with these names — is what makes
// the decision a decision.

const EYEBROW = {
  fontFamily: 'body',
  fontSize: '11px',
  fontWeight: 600,
  letterSpacing: '0.08em',
  textTransform: 'uppercase',
  color: 'fg.muted',
} as const

function NamingBlock({ eyebrow, items, footnote }: {
  eyebrow: string
  items: string[]
  footnote?: string
}) {
  return (
    <Box bg="bg.subtle" border="1px solid" borderColor="border.default" borderRadius="8px"
      p="12px 14px" mt="12px">
      <Text as="span" display="block" {...EYEBROW} mb="7px">{eyebrow}</Text>
      {items.map(i => (
        <Code key={i} display="block" textStyle="codeSmall" bg="transparent" p="0"
          color="fg.default" whiteSpace="pre-wrap" wordBreak="break-word">{i}</Code>
      ))}
      {footnote && (
        <Text fontFamily="body" fontSize="11px" color="fg.muted" mt="8px" lineHeight="1.5">
          {footnote}
        </Text>
      )}
    </Box>
  )
}

export function RecheckModal({ open, onClose, onConfirm, recipe, busy }: {
  open: boolean
  onClose: () => void
  onConfirm: () => void
  recipe: SetupRecipe
  busy?: boolean
}) {
  const cancelRef = useRef<HTMLButtonElement>(null)
  const userSteps = recipe.user_steps.length
  return (
    // Esc and the overlay both close it: nothing has started, so backing out is free.
    // Focus opens on Cancel — the safe half of a sheet that spends a model call.
    <Modal open={open} onOpenChange={o => { if (!o) onClose() }} size="sm"
      initialFocusEl={() => cancelRef.current} aria-label="Re-check how to run this project">
      <ModalHeader>
        <ModalTitle>Re-check how to run this project</ModalTitle>
        <ModalCloseButton />
      </ModalHeader>
      <ModalBody>
        <Text fontFamily="body" fontSize="13px" lineHeight="1.55" color="fg.default">
          This re-reads the repo and proposes a new setup. It uses AI, and it runs the steps
          for real.
        </Text>
        <NamingBlock
          eyebrow="Will be replaced"
          items={recheckReplaced(recipe)}
          footnote="Kept: your answers, your secrets, and the steps you added yourself."
        />
        {userSteps > 0 && (
          <Text fontFamily="body" fontSize="13px" lineHeight="1.55" color="fg.default" mt="12px">
            Your {userSteps} added step{userSteps === 1 ? '' : 's'}{' '}
            {userSteps === 1 ? 'is' : 'are'} kept and stay at the end.
          </Text>
        )}
      </ModalBody>
      <ModalFooter>
        <Flex justify="space-between" w="100%" gap="10px">
          <Button ref={cancelRef} variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="solid" onClick={onConfirm} disabled={busy}>
            {busy ? 'Starting…' : 'Re-check'}
          </Button>
        </Flex>
      </ModalFooter>
    </Modal>
  )
}

export function RemoveModal({ open, onClose, onConfirm, targets, busy }: {
  open: boolean
  onClose: () => void
  onConfirm: () => void
  /** REAL NAMES, every one of them. If this list cannot be built the sheet does not open. */
  targets: string[]
  busy?: boolean
}) {
  const cancelRef = useRef<HTMLButtonElement>(null)
  return (
    <Modal open={open} onOpenChange={o => { if (!o) onClose() }} size="sm"
      initialFocusEl={() => cancelRef.current} aria-label="Remove what setup created">
      <ModalHeader>
        <ModalTitle>Remove what setup created</ModalTitle>
        <ModalCloseButton />
      </ModalHeader>
      <ModalBody>
        <Text fontFamily="body" fontSize="13px" lineHeight="1.55" color="fg.default">
          This removes what setup made on this machine. It does not undo anything your own
          checkout did.
        </Text>
        <NamingBlock eyebrow="Will be removed" items={targets} />
      </ModalBody>
      <ModalFooter>
        <Flex justify="space-between" w="100%" gap="10px">
          <Button ref={cancelRef} variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="danger" onClick={onConfirm} disabled={busy}>
            {busy ? 'Removing…' : 'Remove'}
          </Button>
        </Flex>
      </ModalFooter>
    </Modal>
  )
}
