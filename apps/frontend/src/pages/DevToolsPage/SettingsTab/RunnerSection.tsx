// Settings › Machine token — the token panel plus the one-time install recipe. A box project
// has neither: its box connects itself, and the token it would show is the box's own.

import { Box, Text, Code, Button } from '@varic/ui'
import RunnerTokenPanel from '../RunnerTab/RunnerTokenPanel'

function RunnerSection({ projectId, onBox, appRunner, onOpenYourBox }: {
  projectId: number
  /** The app starts this project's runner itself: no token, no start command. */
  appRunner: boolean
  /** null while the project loads: nothing renders, so no token is ever fetched for a box. */
  onBox: boolean | null
  onOpenYourBox: () => void
}) {
  if (onBox === null) return null
  if (appRunner) {
    return (
      <Text maxW="640px" textStyle="bodySmall" color="fg.muted" lineHeight="1.5">
        The app starts and stops this project&apos;s runner itself. There is nothing to install or copy here.
      </Text>
    )
  }
  if (onBox) {
    return (
      <Box maxW="640px" display="flex" flexDirection="column" gap="12px" alignItems="flex-start">
        <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.5">
          This project runs on your worker, which connects itself. There is nothing to install or copy here.
        </Text>
        <Button variant="outline" size="sm" onClick={onOpenYourBox}>Open Your worker</Button>
      </Box>
    )
  }
  return (
    <Box maxW="640px" display="flex" flexDirection="column" gap="16px">
      <RunnerTokenPanel projectId={projectId} />
      <Box
        border="1px solid"
        borderColor="border.default"
        borderRadius="8px"
        p="14px 16px"
        bg="bg.subtle"
        display="flex"
        flexDirection="column"
        gap="8px"
      >
        <Text textStyle="caption" fontSize="12px" color="fg.muted">
          Install once globally (from the repo root):
        </Text>
        <Code textStyle="code" fontSize="12px" color="fg.default">
          pip install -e ./runner
        </Code>
        <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="4px">
          Then start it once per project from that project&apos;s repo folder using the token shown above.
        </Text>
      </Box>
    </Box>
  )
}

export { RunnerSection }
