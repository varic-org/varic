import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Box, Button, Flex, Link, Logo, Span, Text } from '@varic/ui'
import { colors } from '../design-system'
import { devtoolsService } from '../services/devtoolsService'
import type { Workspace } from '../services/devtoolsService'
import { extractError, statusOf } from '../utils/apiError'
import { useCloudSession, useCloudSessionControls } from '../auth/CloudSessionContext'
import { isDistributionOnlyHost } from '../utils/runnerStatus'

// Accepting an invitation is a browser job start to finish — the emailed link cannot reach
// the desktop app, and the account it acts on is the cloud's. So this page never hands over;
// it finishes the join and sends you to /get-varic, which offers the install.

// Only reached with a session. `accepting` is the entry state because the effect fires
// on the same tick the signed-in branch first renders.
type Phase = 'accepting' | 'joined' | 'wrongAccount' | 'invalid' | 'failed'

export default function InvitePage() {
  const { token } = useParams<{ token: string }>()
  const navigate = useNavigate()
  const connected = useCloudSession()
  const { markConnected } = useCloudSessionControls()

  const [phase, setPhase] = useState<Phase>('accepting')
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  // The 403 body names the address the invitation was sent to — the only place that
  // fact exists on this page, so it is surfaced verbatim rather than paraphrased.
  const [message, setMessage] = useState<string | null>(null)
  const [signingOut, setSigningOut] = useState(false)

  // Where to come back to after signing in or switching accounts.
  const inviteHref = `/invite/${token ?? ''}`

  const attempted = useRef<string | null>(null)

  const accept = useCallback(async (tok: string) => {
    attempted.current = tok
    setPhase('accepting')
    setMessage(null)
    try {
      // Same cold-landing problem as the emailed verification link: django-ninja's
      // SessionAuth checks CSRF, and a sealed desktop session rehydrates the sessionid
      // without a csrftoken. A safe read seeds the pair; skipping it is a 403 on a POST
      // that would otherwise have worked.
      await devtoolsService.seedCsrf()
      const ws = await devtoolsService.acceptInvitation(tok)
      setWorkspace(ws)
      setPhase('joined')
    } catch (err) {
      const status = statusOf(err)
      setMessage(extractError(err))
      // 403 = signed in as the wrong person (recoverable by switching accounts);
      // 404 = the invitation itself is spent (recoverable only by a new one).
      setPhase(status === 403 ? 'wrongAccount' : status === 404 ? 'invalid' : 'failed')
    }
  }, [])

  useEffect(() => {
    if (!token || connected !== true) return
    // Accepting is single-use — it stamps `accepted_at`, so a second POST 404s and would
    // report a successful join as an expired invitation. StrictMode double-invokes this
    // effect, so the guard is load-bearing, not defensive.
    if (attempted.current === token) return
    void accept(token)
    // Deliberately no in-flight `alive` flag: the retry is ref-blocked, so discarding the
    // first result would leave the page stuck on "Joining…" forever with nothing to
    // re-fire it. A late setState on an unmounted component is a no-op in React 18.
  }, [token, connected, accept])

  const handleSignOut = async () => {
    setSigningOut(true)
    try {
      await devtoolsService.logout()
    } catch {
      // A session that cannot be ended server-side is already unusable here; the point
      // of this button is reaching the login form as somebody else.
    }
    // markConnected(false) also clears the had-a-session breadcrumb, which is what keeps
    // /login from greeting a deliberate sign-out with "Your session ended."
    markConnected(false)
    navigate(`/login?next=${encodeURIComponent(inviteHref)}`, { replace: true })
  }

  const card = (children: React.ReactNode) => (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        {children}
      </Box>
    </Flex>
  )

  const notice = (body: React.ReactNode) => (
    <Box
      bg="warning.subtle"
      borderLeft="2px solid"
      borderLeftColor="warning.solid"
      borderRadius="6px"
      px="12px"
      py="10px"
      mb="20px"
      role="status"
    >
      <Text fontSize="13px" lineHeight="1.5" color="fg.default">
        {body}
      </Text>
    </Box>
  )

  // A hand-typed or truncated link never reaches the backend, so it is answered here
  // with the same remedy as a dead one.
  if (!token) {
    return card(
      <>
        {notice(
          <>
            <Span fontWeight={600}>That invitation link is incomplete.</Span> Open the link from
            your email exactly as it was sent, or ask whoever invited you for a new one.
          </>,
        )}
        <Text fontSize="13px" color="fg.muted" textAlign="center" mt={0} mb={0}>
          <Link onClick={() => navigate('/login')} fontWeight={600}>
            Go to sign in
          </Link>
        </Text>
      </>,
    )
  }

  if (connected === undefined) {
    return card(
      <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb={0} role="status">
        Checking your invitation…
      </Text>,
    )
  }

  // Signed out. Which workspace this is for is only knowable to an authenticated
  // caller, so the copy stays neutral instead of naming one we would be guessing at.
  if (connected === false) {
    return card(
      <>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mt="-8px" mb="8px">
          Join your team on varic
        </Text>
        <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mb="24px">
          Create your account to accept the invitation. We&rsquo;ll add you to the workspace as
          soon as you&rsquo;re signed in.
        </Text>
        <Button
          variant="solid"
          fullWidth
          fontWeight={600}
          onClick={() => navigate(`/signup?invite_token=${encodeURIComponent(token)}`)}
        >
          Create an account
        </Button>
        {/* The token rides along so signing in lands back here and accepts, rather than
            dumping the user on the projects list with the invitation unredeemed. */}
        <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="16px" mb={0}>
          Already have an account?{' '}
          <Link onClick={() => navigate(`/login?next=${encodeURIComponent(inviteHref)}`)} fontWeight={600}>
            Sign in
          </Link>
        </Text>
      </>,
    )
  }

  if (phase === 'accepting') {
    return card(
      <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb={0} role="status">
        Joining the workspace…
      </Text>,
    )
  }

  if (phase === 'joined') {
    const name = workspace?.name ?? 'your workspace'
    return card(
      <>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mt="-8px" mb="8px">
          You&rsquo;re in
        </Text>
        <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mb="24px">
          You joined <Span color="fg.default" fontWeight={600}>{name}</Span>. It&rsquo;s now your
          active workspace.
        </Text>
        <Button
          variant="solid"
          fullWidth
          fontWeight={600}
          overflow="hidden"
          // On the cloud web build /devtools only bounces through RequireDesktopApp,
          // so send them where they are actually going and skip the flash.
          onClick={() =>
            navigate(isDistributionOnlyHost() ? '/get-varic' : '/devtools', { replace: true })
          }
        >
          {/* The button clips a long workspace name rather than blowing out the card —
              the full name is spelled out in the sentence above it. */}
          <Span minW={0} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
            Continue to {name}
          </Span>
        </Button>
      </>,
    )
  }

  if (phase === 'wrongAccount') {
    return card(
      <>
        {notice(
          <>
            <Span fontWeight={600}>Wrong account.</Span> {message}
          </>,
        )}
        <Button
          variant="solid"
          fullWidth
          fontWeight={600}
          loading={signingOut}
          loadingText="Signing out..."
          onClick={handleSignOut}
        >
          Sign out and try again
        </Button>
        <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="16px" mb={0}>
          <Link
            onClick={() =>
              navigate(isDistributionOnlyHost() ? '/get-varic' : '/devtools')
            }
            fontWeight={600}
          >
            Stay signed in as this account
          </Link>
        </Text>
      </>,
    )
  }

  if (phase === 'invalid') {
    return card(
      <>
        {notice(
          <>
            <Span fontWeight={600}>This invitation is no longer valid.</Span> It may have expired,
            been revoked, or already been used. Ask whoever invited you to send a new one.
          </>,
        )}
        <Button
          variant="outline"
          fullWidth
          fontWeight={600}
          // Same reason as the 'joined' branch above.
          onClick={() =>
            navigate(isDistributionOnlyHost() ? '/get-varic' : '/devtools', { replace: true })
          }
        >
          Continue to varic
        </Button>
      </>,
    )
  }

  // Anything that is neither a rejection nor a dead invitation — a network drop, a 500.
  // Retrying is safe: if the accept had actually landed, the retry answers 404 and the
  // page says so, which is still the truth about where the user stands.
  return card(
    <>
      <Text color={colors.riskOff} fontSize="13px" lineHeight="1.5" textAlign="center" mt="-8px" mb="20px" role="alert">
        {message}
      </Text>
      <Button variant="solid" fullWidth fontWeight={600} onClick={() => void accept(token)}>
        Try again
      </Button>
    </>,
  )
}
