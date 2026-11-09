import { useEffect, useState } from 'react'
import { Navigate, Routes, Route } from 'react-router-dom'
import { Box, Flex, Text } from '@varic/ui'
import { colors } from './design-system'
import GlancePage from './glance/GlancePage'
import JobLogPage from './detail/JobLogPage'
import LoginPage from './auth/LoginPage'
import NotAuthorizedPage from './auth/NotAuthorizedPage'
import { authClient, type MeOut } from './auth/authClient'

type AuthState =
  | { status: 'loading' }
  | { status: 'out' }
  | { status: 'in'; me: MeOut } // is_staff === true
  | { status: 'denied'; me: MeOut } // authenticated, not staff

export default function App() {
  const [auth, setAuth] = useState<AuthState>({ status: 'loading' })

  const settle = (me: MeOut) =>
    setAuth(me.is_staff ? { status: 'in', me } : { status: 'denied', me })

  useEffect(() => {
    let alive = true
    authClient
      .me()
      .then((me) => alive && settle(me))
      .catch(() => alive && setAuth({ status: 'out' }))
    return () => {
      alive = false
    }
  }, [])

  // A /ops poll hitting 401 means the staff session lapsed → back to login.
  // But a non-staff user (status 'denied') ALSO gets 401 from /ops on every poll;
  // routing them to login would re-trigger the post-login bounce loop, so keep
  // them on the terminal denied screen instead.
  useEffect(() => {
    const onUnauthorized = () =>
      setAuth((s) => (s.status === 'denied' ? s : { status: 'out' }))
    window.addEventListener('control-panel:unauthorized', onUnauthorized)
    return () => window.removeEventListener('control-panel:unauthorized', onUnauthorized)
  }, [])

  if (auth.status === 'loading') {
    return (
      <Flex h="100vh" align="center" justify="center" bg={colors.bg}>
        <Box>
          <Text textStyle="body" fontSize="13px" color={colors.muted}>
            authenticating…
          </Text>
        </Box>
      </Flex>
    )
  }

  if (auth.status === 'out') {
    return <LoginPage onLogin={settle} />
  }

  if (auth.status === 'denied') {
    return <NotAuthorizedPage onLogout={() => setAuth({ status: 'out' })} />
  }

  return (
    <Routes>
      <Route path="/" element={<GlancePage />} />
      <Route path="/jobs/:jobId" element={<JobLogPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
