// The create-time caveat, handed over by ProjectsPage on the navigation that created the
// project — that page unmounts on this route change, so this is where the user actually
// sees it.
//
// PERSISTENT AND DISMISSIBLE, not timed like the ship toast: "the credential will not
// survive a restart" is a durable, actionable fact and a timer loses it. Polite
// (`status`), because the create WORKED and an assertive interrupt would talk over the
// route change's own announcement; the region is mounted EMPTY ahead of the words — see
// WarningLive.
import { useEffect, useState } from 'react'
import { Box, Button, Flex } from '@varic/ui'
import { WarningBox, WarningLive } from '../../components/WarningBox'
import { CAVEAT_DOORS } from '../../utils/routeCaveat'
import type { CaveatDoor, CreateCaveat } from '../../utils/routeCaveat'

export interface CredentialCaveatToastProps {
  caveat: CreateCaveat | null
  onDismiss: () => void
  onOpen: (tab: 'settings' | 'integrations', section: string) => void
}

export function CredentialCaveatToast(
  { caveat, onDismiss, onOpen }: CredentialCaveatToastProps,
) {
  const [opened, setOpened] = useState<CaveatDoor[]>([])
  useEffect(() => setOpened([]), [caveat])
  const doors = caveat ? caveat.doors.filter(d => !opened.includes(d)) : []
  // The title and body never change on a press: new words would be announced again.
  const open = (door: CaveatDoor) => {
    if (doors.length === 1) onDismiss()
    else setOpened(o => [...o, door])
    onOpen(CAVEAT_DOORS[door].tab, CAVEAT_DOORS[door].section)
  }
  return (
    <WarningLive announce="status">
      {caveat && (
        <Box position="fixed" bottom="24px" left="24px" zIndex={9999} maxW="380px"
          bg="bg.surface" border="1px solid" borderColor="border.default"
          borderRadius="8px" p="10px" boxShadow="md">
          {/* GENERIC, because the producers differ (a credential, a variable, a GitHub repo, a
              runner): the body says which, the title only how many. */}
          <WarningBox
            title={caveat.parts.length === 1 ? 'Created — one thing didn’t finish' : 'Created — some things didn’t finish'}
            body={caveat.parts.join(' ')} />
          {/* R294: a caveat that names a problem and no way to fix it is half a message. Each
              door is the page that fixes one of them; a caveat with none says its own remedy. */}
          <Flex justify="flex-end" gap="8px" mt="8px" wrap="wrap">
            {doors.map(door => (
              <Button key={door} variant="ghost" size="sm" onClick={() => open(door)}>
                {CAVEAT_DOORS[door].label}
              </Button>
            ))}
            <Button variant="outline" size="sm" onClick={onDismiss}>Dismiss</Button>
          </Flex>
        </Box>
      )}
    </WarningLive>
  )
}
