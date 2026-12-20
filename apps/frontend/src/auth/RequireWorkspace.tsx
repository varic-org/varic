import { useCallback, useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { Flex, Logo, Text } from '@varic/ui'
import { nextParam } from '../utils/signupHref'
import { devtoolsService } from '../services/devtoolsService'

const SLOW_MS = 600

/**
 * The second gate. RequireCloudSession answers "is anyone signed in"; this answers
 * "does that person hold a workspace" — and membership is mandatory, so every
 * signed-in surface sits behind both.
 *
 * The two are deliberately separate rather than one combined probe. A signed-out
 * user and a signed-in user with no workspace need opposite destinations (/login
 * versus /onboarding), and collapsing them is how you end up telling a brand-new
 * account that its session expired.
 */
export default function RequireWorkspace() {
  const location = useLocation()
  // undefined = still asking. Distinguishing that from `false` is the whole point:
  // rendering the redirect while unresolved would flash onboarding at a member.
  const [hasWorkspace, setHasWorkspace] = useState<boolean | undefined>(undefined)
  const [slow, setSlow] = useState(false)

  const probe = useCallback(() => {
    devtoolsService.listWorkspaces().then(
      rows => setHasWorkspace(rows.some(w => w.status === 'active')),
      // Fail OPEN, unlike the session gate. An unreachable backend is not evidence
      // that the user has no workspace, and sending a member to onboarding would
      // invite them to create a duplicate of the workspace they already own. The
      // routes below will 403 honestly if we guessed wrong.
      () => setHasWorkspace(true),
    )
  }, [])

  useEffect(probe, [probe])

  useEffect(() => {
    if (hasWorkspace !== undefined) return
    const t = setTimeout(() => setSlow(true), SLOW_MS)
    return () => clearTimeout(t)
  }, [hasWorkspace])

  if (hasWorkspace === undefined) {
    if (!slow) return null
    return (
      <Flex h="100vh" justify="center" align="center" direction="column" gap="16px" bg="bg.canvas">
        <Logo height={30} />
        <Text fontSize="13px" color="fg.muted" role="status">
          Loading your workspace…
        </Text>
      </Flex>
    )
  }

  if (!hasWorkspace) {
    const next = location.pathname + location.search
    return <Navigate to={`/onboarding?next=${nextParam(next)}`} replace />
  }

  return <Outlet />
}
