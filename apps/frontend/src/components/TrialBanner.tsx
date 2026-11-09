import { Box, Flex, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { isTrialServer } from '../utils/runnerStatus'

export const TRIAL_TITLE = 'Trial mode: this server is not secure (HTTP).'
export const TRIAL_FIX = 'sudo varic set-domain --domain D --email E'

// A trial server (`install.sh --trial`) serves plain HTTP on its IP, so every password and
// key crosses the network in the clear. Said on every page, signed in or not, with no way to
// dismiss it: the only way to lose it is to fix it.
export function TrialBanner() {
  if (!isTrialServer()) return null
  return (
    <Flex
      aria-live="polite"
      position="fixed" bottom="16px" left="16px" zIndex="toast" maxW="min(420px, calc(100vw - 32px))"
      align="flex-start" gap="10px" px="12px" py="9px" borderRadius="8px"
      bg="danger.subtle" border="1px solid" borderColor="danger.solid"
    >
      <Box as="span" display="flex" color="danger.solid" pt="1px" flexShrink="0" aria-hidden="true">
        <TriangleAlert size={15} />
      </Box>
      <Box flex="1" minW="0">
        <Text textStyle="bodySmall" fontWeight="700" color="fg.default">{TRIAL_TITLE}</Text>
        <Text textStyle="caption" color="fg.default" mt="2px">Add a domain:</Text>
        <Text textStyle="codeSmall" color="fg.default" wordBreak="break-word">{TRIAL_FIX}</Text>
      </Box>
    </Flex>
  )
}
