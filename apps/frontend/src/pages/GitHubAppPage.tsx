import { useEffect, useRef } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { Box, Button, Flex, Link, Logo, Text } from '@varic/ui'
import { colors } from '../design-system'
import { useOpenInApp } from '../hooks/useOpenInApp'
import { resumeQuery } from '../utils/githubReturn'
import { githubUrl } from '../utils/openInApp'

/**
 * GitHub's answer on its way to the desktop app, which finishes the connection on the sign-in it
 * already has. Outside every gate: the point is that this browser needs no Varic account.
 *
 * Nothing tells a page whether the app opened (utils/openInApp.ts), so the copy is true either
 * way, and the sign-in (`/github/finish`) stays one click off for a browser that cannot open it.
 */
export default function GitHubAppPage() {
  const query = resumeQuery(useLocation().search)
  if (query === null) return <Navigate to="/github/return?github=error&reason=missing_state" replace />
  return <HandOver query={query} />
}

function HandOver({ query }: { query: string }) {
  const { fire, settled } = useOpenInApp('', githubUrl(query))
  // Once per load: StrictMode runs the effect twice, and the browser asks once per fire.
  const fired = useRef(false)
  useEffect(() => {
    if (fired.current) return
    fired.current = true
    fire()
  }, [fire])

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px">
          Finishing in the Varic app
        </Text>
        <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="24px" role="status">
          If your browser asks, allow it to open Varic. You can close this tab once the app opens.
        </Text>
        <Button variant="solid" fullWidth fontWeight={600} onClick={fire}>
          Open Varic
        </Button>
        {settled && (
          <Text fontSize="12px" lineHeight="1.6" color="fg.muted" textAlign="center" mt="16px" mb={0}>
            App didn’t open?{' '}
            <Link href={`/github/finish?${query}`} fontWeight={600}>
              Finish in this browser
            </Link>
            .
          </Text>
        )}
      </Box>
    </Flex>
  )
}
