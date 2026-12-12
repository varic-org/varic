import { useLocation } from 'react-router-dom'
import { Box, Button, Flex, Logo, Text } from '@varic/ui'
import { useOpenInApp } from '../hooks/useOpenInApp'
import { returnPageSentence } from './DevToolsPage/IntegrationsTab/signIn'

/**
 * Where a sign-in that started in the desktop app ends: the SYSTEM browser, which may be signed
 * in to nothing here. Outside every gate, like /github/return — a gate in front of it is a
 * redirect that drops the sentence. The app's own row has polled the answer already; this page
 * only says it and offers the way back.
 */
export default function SignInReturnPage() {
  const { search } = useLocation()
  const { fire } = useOpenInApp('')
  return (
    <Flex h="100vh" justify="center" align="center" bg="bg.canvas">
      <Box bg="bg.surface" border="1px solid" borderColor="border.default" borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px"><Logo height={30} /></Flex>
        <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="24px" role="status">
          {returnPageSentence(search)}
        </Text>
        <Button variant="solid" fullWidth fontWeight={600} onClick={fire}>Open varic</Button>
      </Box>
    </Flex>
  )
}
