import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { Flex, Logo, Text } from '@varic/ui'
import { nextParam } from '../utils/signupHref'
import { clearCloudSessionBreadcrumb, hadCloudSession, lastProbeWasAuthoritative, useCloudSession } from './CloudSessionContext'

const SLOW_MS = 600
const LOGIN_FALLBACK = '/devtools'

// Layout route. /login lives outside this subtree, so the gate can never mount there
// and can never redirect to a route it guards.
export default function RequireCloudSession() {
  const connected = useCloudSession()
  const location = useLocation()
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    if (connected !== undefined) return
    const t = setTimeout(() => setSlow(true), SLOW_MS)
    return () => clearTimeout(t)
  }, [connected])

  // Only an authoritative "not connected" separates an ended session from a first
  // launch; a probe we couldn't complete says nothing and leaves the breadcrumb alone.
  const expired = connected === false && lastProbeWasAuthoritative() && hadCloudSession()

  // Consumed here, not at probe time: the breadcrumb is spent by the notice actually
  // being shown, so a hard load of /login can't silently burn it. Effect, not render —
  // render must stay pure under StrictMode's double invoke.
  useEffect(() => {
    if (expired) clearCloudSessionBreadcrumb()
  }, [expired])

  if (connected === undefined) {
    if (!slow) return null
    return (
      <Flex h="100vh" justify="center" align="center" direction="column" gap="16px" bg="bg.canvas">
        <Logo height={30} />
        <Text fontSize="13px" color="fg.muted" role="status">
          Connecting…
        </Text>
      </Flex>
    )
  }

  if (!connected) {
    const path = location.pathname + location.search
    const params: string[] = []
    if (path !== LOGIN_FALLBACK) params.push(`next=${nextParam(path)}`)
    if (expired) params.push('reason=expired')
    return <Navigate to={params.length ? `/login?${params.join('&')}` : '/login'} replace />
  }

  return <Outlet />
}
