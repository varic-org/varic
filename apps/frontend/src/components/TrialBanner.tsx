import { Box, Flex, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { isTrialServer } from '../utils/runnerStatus'

export const TRIAL_TITLE = 'Trial mode: this server is not secure (HTTP).'
export const TRIAL_FIX = 'sudo varic set-domain --domain D --email E'

// A trial server (`install.sh --trial`) serves plain HTTP on its IP, so every password and
// key crosses the network in the clear. Said on every page, signed in or not, with no way to
// dismiss it: the only way to lose it is to fix it.
//
// It sits in the header's empty middle, not in a corner: fixed to the bottom-left it covered
// the rail's bottom group (Workers, Settings) and their clicks never landed — on a 1280×800
// window a trial user could not open the page the installer sends them to (first stranger install,
// 2026-11-30). The top middle is free on every page, the login page included.
export function TrialBanner() {
  if (!isTrialServer()) return null
  return (
    <Flex
      aria-live="polite"
      position="fixed" top="6px" left="50%" transform="translateX(-50%)" zIndex="toast"
      maxW="min(720px, calc(100vw - 32px))"
      align="center" gap="10px" px="12px" py="5px" borderRadius="8px"
      bg="danger.subtle" border="1px solid" borderColor="danger.solid"
    >
      <Box as="span" display="flex" color="danger.solid" flexShrink="0" aria-hidden="true">
        <TriangleAlert size={15} />
      </Box>
      <Flex wrap="wrap" columnGap="8px" rowGap="2px" align="baseline" minW="0">
        <Text textStyle="bodySmall" fontWeight="700" color="fg.default">{TRIAL_TITLE}</Text>
        <Text textStyle="caption" color="fg.default">Add a domain:</Text>
        <Text textStyle="codeSmall" color="fg.default" wordBreak="break-word">{TRIAL_FIX}</Text>
      </Flex>
    </Flex>
  )
}
