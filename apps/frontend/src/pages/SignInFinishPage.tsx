import { useEffect, useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { Flex, Logo, Text } from '@varic/ui'
import { connectionService } from '../services/connectionService'

/**
 * The second half of a callback that reached a browser nobody was signed in to (the desktop
 * app's cloud view sends the vendor's page to the system browser). Behind the session gate,
 * which is the whole mechanism: by the time this renders there is a session, and the same
 * callback is asked again — ONCE, because the vendor honours a code a single time.
 */
export default function SignInFinishPage() {
  const { search } = useLocation()
  const sent = useRef(false)
  useEffect(() => {
    if (sent.current) return
    sent.current = true
    window.location.replace(connectionService.signInResumeUrl(search))
  }, [search])
  return (
    <Flex h="100vh" justify="center" align="center" direction="column" gap="16px" bg="bg.canvas">
      <Logo height={30} />
      <Text fontSize="13px" color="fg.muted" role="status">Finishing the sign-in…</Text>
    </Flex>
  )
}
