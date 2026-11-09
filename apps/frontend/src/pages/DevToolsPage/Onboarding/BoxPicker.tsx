import { forwardRef } from 'react'
import { Badge, Box, Button, Flex, Menu, MenuContent, MenuItem, MenuLabel, MenuSeparator, MenuTrigger, Text } from '@varic/ui'
import type { ButtonProps } from '@varic/ui'
import { Check, Plus, Star, Trash2 } from '@varic/ui/icons'
import type { BoxRow } from '../../../services/devtoolsService/boxesApi'
import { boxLine } from './onboardingState'
import type { BoxAdminAction } from './onboardingState'

export function PulseDot() {
  return (
    <Box as="span" w="8px" h="8px" borderRadius="50%" bg="accent.solid" flexShrink={0}
      animation="pulse 1.4s ease-in-out infinite" aria-hidden="true" />
  )
}

/** The accent-coloured text button the checklist uses for its trailing actions. A ref, because
 *  "Change" is also a menu trigger. */
export const StepLink = forwardRef<HTMLButtonElement, ButtonProps>(function StepLink(props, ref) {
  return (
    <Button ref={ref} variant="plain" color="accent.solid" fontSize="13px" fontWeight={400}
      whiteSpace="nowrap" flexShrink={0} _hover={{ textDecoration: 'underline' }} {...props} />
  )
})

// "Change": which of the workspace's boxes this project runs on. Choosing another asks first
// (MoveBoxConfirm), then is one PATCH; a new server is one more row, reached from the bottom of
// the same menu. An admin also gets the workspace's own chores there: the default, and a dead box.
export function BoxPicker({ boxes, currentId, pending, actions, open, onOpenChange, onSelect, onAction, onAddServer }: {
  boxes: BoxRow[]
  currentId: number | null
  /** A server whose install command is out but which has not connected yet. */
  pending: boolean
  actions: BoxAdminAction[]
  open: boolean
  onOpenChange: (open: boolean) => void
  onSelect: (box: BoxRow) => void
  onAction: (action: BoxAdminAction) => void
  /** An admin's alone: adding a box mints an install command. */
  onAddServer?: () => void
}) {
  const now = Date.now()
  return (
    <Menu open={open} onOpenChange={e => onOpenChange(e.open)} positioning={{ placement: 'bottom-start', gutter: 6 }}>
      <MenuTrigger asChild>
        <StepLink aria-haspopup="menu">Change</StepLink>
      </MenuTrigger>
      <MenuContent minW="280px" aria-label="Choose a worker">
        <MenuLabel>Workspace workers</MenuLabel>
        {boxes.map(b => (
          <MenuItem key={b.id} value={`box-${b.id}`} onClick={() => onSelect(b)}>
            <Flex as="span" align="center" gap="10px" flex="1" minW="0">
              <Box as="span" w="8px" h="8px" borderRadius="50%" flexShrink={0}
                bg={!b.last_seen_at ? 'fg.muted' : b.online ? 'success.solid' : 'warning.solid'} />
              <Box as="span" flex="1" minW="0">
                <Text as="span" display="block" fontSize="13px" fontWeight={600} lineHeight="1.5">{b.name}</Text>
                <Text as="span" display="block" fontSize="11px" color="fg.muted" lineHeight="1.4">{boxLine(b, now)}</Text>
              </Box>
              {b.is_default && <Badge tone="neutral">Default</Badge>}
              <Box as="span" w="12px" display="flex" color="accent.solid" ml="auto">
                {b.id === currentId && <Check size={12} />}
              </Box>
            </Flex>
          </MenuItem>
        ))}
        {pending && (
          <MenuItem value="pending" disabled>
            <Flex as="span" align="center" gap="10px" flex="1" minW="0">
              <PulseDot />
              <Box as="span" flex="1" minW="0">
                <Text as="span" display="block" fontSize="13px" fontWeight={600} lineHeight="1.5">New worker</Text>
                <Text as="span" display="block" fontSize="11px" color="fg.muted" lineHeight="1.4">Waiting for your worker…</Text>
              </Box>
            </Flex>
          </MenuItem>
        )}
        {actions.length > 0 && <MenuSeparator />}
        {actions.map(a => (
          <MenuItem key={`${a.kind}-${a.box.id}`} value={`${a.kind}-${a.box.id}`}
            tone={a.kind === 'remove' ? 'danger' : 'default'} onClick={() => onAction(a)}>
            <Box as="span" display="flex" color={a.kind === 'remove' ? undefined : 'fg.muted'}>
              {a.kind === 'remove' ? <Trash2 size={14} /> : <Star size={14} />}
            </Box>
            {a.kind === 'remove' ? `Remove ${a.box.name}…` : `Make ${a.box.name} the default`}
          </MenuItem>
        ))}
        {onAddServer && <MenuSeparator />}
        {onAddServer && (
          <MenuItem value="add-server" onClick={onAddServer}>
            <Box as="span" display="flex" color="fg.muted"><Plus size={14} /></Box>
            Add a new worker
          </MenuItem>
        )}
      </MenuContent>
    </Menu>
  )
}
