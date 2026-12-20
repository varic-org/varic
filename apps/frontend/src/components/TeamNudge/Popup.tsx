import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Modal, Text } from '@varic/ui'
import { NEW_CLOUD_WORKSPACE_PATH } from '../WorkspaceSwitcher'
import { Scene } from './faces'
import { neverAgain, popupClosed } from './store'

/** A new reason each time, in the order they come (schedule.ts POPUP_HOURS). */
export const POPUPS = [
  { title: 'Bring everyone together', line: 'One shared space where your team and AI agents work side by side.' },
  { title: 'Share the chat, not a screenshot', line: 'Your team opens it and carries on from where you stopped.' },
  { title: 'Run your agents together', line: 'Set one up once. The whole team can use it.' },
  { title: 'One AI key for everyone', line: 'Connect it once, and your team can start asking.' },
  { title: 'Your team is one invite away', line: 'Add their emails, and you’re all in one shared space.' },
]

export function TeamPopup({ n }: { n: number }) {
  const navigate = useNavigate()
  const { title, line } = POPUPS[n]
  return (
    <Modal open size="md" aria-label={title} onOpenChange={o => { if (!o) popupClosed() }}>
      <Flex bg="accent.subtle" align="center" justify="center" py="28px" px="20px" flexShrink={0}><Scene n={n} /></Flex>
      <Box px="26px" pt="22px" pb="24px">
        <Modal.Title><Text as="span" textStyle="display" fontSize="28px">{title}</Text></Modal.Title>
        <Text textStyle="body" color="fg.muted" mt="6px">{line}</Text>
        <Flex align="center" gap="8px" mt="20px" wrap="wrap">
          <Button onClick={() => { popupClosed(); navigate(NEW_CLOUD_WORKSPACE_PATH) }}>Bring my team</Button>
          <Button variant="outline" onClick={popupClosed}>Later</Button>
          <Button variant="link" ml="auto" color="fg.muted" textDecoration="underline" onClick={neverAgain}>Never show again</Button>
        </Flex>
      </Box>
    </Modal>
  )
}
