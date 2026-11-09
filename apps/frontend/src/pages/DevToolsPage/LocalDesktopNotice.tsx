import { useNavigate } from 'react-router-dom'
import { Box, Flex, Text, Button } from '@varic/ui'
import { ExecutionModeBadge } from '../../design-system/components/ExecutionModeBadge'

// A project that runs on someone's computer, opened on the WEB — deep link or
// list navigation. Nothing here can operate it (its code and runner live on the
// desktop machine), so the whole tab shell is replaced by this pane instead of
// rendering cloud surfaces that lie (permanent amber RunnerPanel, wrong
// Credentials form, ops-console link). Skeleton mirrors CloudOnlyNotice,
// its exact mirror image on the other host.
//
// One real action only: back to the list. A `varic://` scheme now exists (lib/deeplink.js),
// so an "Open desktop app" button is finally BUILDABLE here — it is still not built, because
// this pane is reached by browsing to such a project rather than by following a link to a specific
// destination, and the hand-off's whole value is carrying one. Wiring it is a real option,
// not a blocked one; see /open (OpenInAppPage) for the shape it would take.
export default function LocalDesktopNotice({ projectName }: { projectName?: string }) {
  const navigate = useNavigate()
  return (
    <Box h="100%" display="flex" alignItems="center" justifyContent="center" p="40px">
      <Flex
        direction="column"
        align="center"
        gap="10px"
        maxW="520px"
        m="auto"
        textAlign="center"
        bg="bg.subtle"
        border="1px solid"
        borderColor="border.default"
        borderRadius="10px"
        p="28px 32px"
      >
        <ExecutionModeBadge executionMode="local" />
        <Text textStyle="body" fontWeight={700} color="fg.default">
          {projectName ? `${projectName} runs on the desktop app` : 'This project runs on the desktop app'}
        </Text>
        <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6">
          Its code and its builds live on the machine where the varic desktop app is
          installed — there's nothing to operate from the browser. Open the desktop
          app on that machine to work on it.
        </Text>
        <Button variant="link" color="accent.solid" fontWeight={600} onClick={() => navigate('/')}>
          Back to projects
        </Button>
      </Flex>
    </Box>
  )
}
