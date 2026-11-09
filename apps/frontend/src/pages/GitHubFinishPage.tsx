import { useEffect, useRef } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { Flex, Logo, Text } from '@varic/ui'
import { githubService } from '../services/githubService'
import { resumeQuery } from '../utils/githubReturn'

/**
 * The second half of a GitHub callback that arrived in a browser nobody was signed in to.
 *
 * The hosted pages inside the desktop app send GitHub to the SYSTEM browser, and the callback
 * completes only for the exact user who started the flow — so an anonymous arrival is sent
 * here instead of being refused. This route sits behind the session gate, which is the whole
 * mechanism: a signed-out visit bounces through /login?next=… and lands back with the query
 * intact. By the time this renders there IS a session, and the same callback is asked again.
 *
 * A FULL NAVIGATION, not an API call: the callback answers with redirects (on to GitHub's
 * install page, to /open, to /github/return) and the browser has to follow them. `replace`, so
 * Back does not re-spend a code GitHub honours once.
 */
export default function GitHubFinishPage() {
  const { search } = useLocation()
  const query = resumeQuery(search)

  // ONCE. GitHub honours a code a single time, and dev's StrictMode runs an effect twice: the
  // second navigation would reach the callback after the first spent the code, and print
  // "GitHub rejected the connection" over a row that connected.
  const sent = useRef(false)
  useEffect(() => {
    if (query === null || sent.current) return
    sent.current = true
    window.location.replace(githubService.callbackResumeUrl(query))
  }, [query])

  if (query === null) return <Navigate to="/github/return?github=error&reason=missing_state" replace />

  return (
    <Flex h="100vh" justify="center" align="center" direction="column" gap="16px" bg="bg.canvas">
      <Logo height={30} />
      <Text fontSize="13px" color="fg.muted" role="status">
        Finishing the GitHub connection…
      </Text>
    </Flex>
  )
}
