import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, Logo, Text } from '@varic/ui'
import { colors } from '../design-system'
import { useOpenInApp } from '../hooks/useOpenInApp'
import { devtoolsService } from '../services/devtoolsService'
import { githubReturnSentence, offersSignOut } from '../utils/githubReturn'
import { isCloudWindowHost } from '../utils/runnerStatus'

/**
 * Where a Connect GitHub that started in the desktop app says why it did not finish.
 *
 * Its own page, outside every gate, because the browser reading it is the SYSTEM one: the
 * projects page (where the web flow prints the same reasons) sits behind the desktop gate
 * there and folds into /get-varic, dropping the reason on the way. This browser may also be
 * signed out, or signed in as somebody else — which is one of the reasons it has to print.
 *
 * The button only brings the app forward (a bare `varic://open`): the retry is the Connect
 * button the user pressed in the first place, and it is over there.
 */
export default function GitHubReturnPage() {
  // An OLD desktop shell still opens GitHub as a child window of the cloud view, and a failed
  // desktop flow ends here: the page that pressed Connect is right behind it and says the
  // same thing from its own poll, and `varic://` is refused inside the app — so this copy
  // would be a stray window with a dead button. Checked in a component that calls no hook.
  if (isCloudWindowHost() && window.opener && window.opener !== window) {
    window.close()
    return null
  }
  return <GitHubReturn />
}

function GitHubReturn() {
  const [params] = useSearchParams()
  const { fire } = useOpenInApp('')
  const reason = params.get('reason') || ''
  // 'out' once this browser has been signed out here; the sentence then names the next step.
  const [signOut, setSignOut] = useState<'idle' | 'busy' | 'out'>('idle')
  const leave = () => {
    setSignOut('busy')
    devtoolsService.logout().then(() => setSignOut('out'), () => setSignOut('idle'))
  }

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px">
          GitHub isn’t connected
        </Text>
        <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="24px" role="alert">
          {signOut === 'out'
            ? 'Signed out of Varic in this browser. Press Connect GitHub in the app again.'
            : githubReturnSentence(reason)}
        </Text>
        <Button variant="solid" fullWidth fontWeight={600} onClick={fire}>
          Open varic
        </Button>
        {offersSignOut(reason) && signOut !== 'out' && (
          <Button variant="ghost" fullWidth mt="8px" loading={signOut === 'busy'} onClick={leave}>
            Sign out of Varic in this browser
          </Button>
        )}
      </Box>
    </Flex>
  )
}
