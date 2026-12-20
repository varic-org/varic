import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Box, Button, Field, Flex, Input, Link, Logo, Span, Text } from '@varic/ui'
import { colors } from '../design-system'
import { devtoolsService } from '../services/devtoolsService'
import type { InvitePreview } from '../services/devtoolsService'
import { extractError, statusOf } from '../utils/apiError'
import { useCloudSession, useCloudSessionControls } from '../auth/CloudSessionContext'
import { isDistributionOnlyHost } from '../utils/runnerStatus'
import { KindBadge } from '../components/WorkspaceKind'
import { PasswordRules } from '../components/PasswordRules'

// The invite link's own front door, outside every gate: the link reaches people with no
// session and often no account. It reads the invite first (public), then either joins
// with a password (signed out) or redeems it for the session already here (signed in).
// Accepting is a browser job start to finish — the emailed link cannot reach the desktop
// app — so it ends at /get-varic on the cloud web build.

// 'refused' = a 409 the person cannot retry past (suspended, or the address already has an
// account the server can't sign into here): its message is the whole answer.
type Phase = 'loading' | 'form' | 'joining' | 'wrongAccount' | 'invalid' | 'refused' | 'failed'

export default function InvitePage() {
  const { token } = useParams<{ token: string }>()
  const navigate = useNavigate()
  const connected = useCloudSession()
  const { markConnected } = useCloudSessionControls()

  const [phase, setPhase] = useState<Phase>('loading')
  const [invite, setInvite] = useState<InvitePreview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [currentEmail, setCurrentEmail] = useState<string | null>(null)
  const attempted = useRef<string | null>(null)

  const home = isDistributionOnlyHost() ? '/get-varic' : '/devtools'

  const load = useCallback(() => {
    if (!token) return
    setPhase('loading')
    setError(null)
    devtoolsService
      .getInvitation(token)
      .then(setInvite)
      .catch(err => {
        setError(extractError(err))
        setPhase(statusOf(err) === 404 ? 'invalid' : 'failed')
      })
  }, [token])

  useEffect(load, [load])

  const accept = useCallback(
    async (tok: string) => {
      attempted.current = tok
      setPhase('joining')
      setError(null)
      try {
        // A sealed desktop session rehydrates the sessionid without a csrftoken; a safe
        // read seeds the pair, or this POST 403s for a reason that is not the account.
        await devtoolsService.seedCsrf()
        await devtoolsService.acceptInvitation(tok)
        navigate(home, { replace: true })
      } catch (err) {
        const status = statusOf(err)
        if (status === 403) {
          setPhase('wrongAccount')
          devtoolsService.me().then(m => setCurrentEmail(m.email || null)).catch(() => {})
        } else if (status === 404) {
          setPhase('invalid')
        } else if (status === 409) {
          setError(extractError(err))
          setPhase('refused')
        } else {
          setError(extractError(err))
          setPhase('failed')
        }
      }
    },
    [navigate, home],
  )

  useEffect(() => {
    if (!token || !invite || connected === undefined) return
    if (connected === false) {
      setPhase('form')
      return
    }
    // Accepting is single-use — it stamps `accepted_at`, so a second POST 404s and would
    // report a successful join as a dead link. StrictMode double-invokes this effect, so
    // the guard is load-bearing, not defensive.
    if (attempted.current === token) return
    void accept(token)
  }, [token, invite, connected, accept])

  const join = (e: FormEvent) => {
    e.preventDefault()
    if (!token || !password || busy) return
    setBusy(true)
    setError(null)
    devtoolsService
      .joinInvitation(token, password)
      .then(() => {
        markConnected(true)
        navigate(home, { replace: true })
      })
      .catch(err => {
        // A wrong password's 401 carries the copy ("That password doesn't match this account.").
        const status = statusOf(err)
        if (status === 404) return setPhase('invalid')
        setError(extractError(err))
        if (status === 409) setPhase('refused')
      })
      .finally(() => setBusy(false))
  }

  const signOut = async () => {
    setBusy(true)
    try {
      await devtoolsService.logout()
    } catch {
      // A session that cannot be ended server-side is already unusable here; the point
      // of this button is reaching the join form as the invited address.
    }
    // Also clears the had-a-session breadcrumb. Staying on this page re-renders it as
    // the signed-out join form.
    markConnected(false)
    setCurrentEmail(null)
    setPassword('')
    setBusy(false)
  }

  const card = (children: ReactNode) => (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        {children}
      </Box>
    </Flex>
  )

  const notice = (body: ReactNode) => (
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

  const status = (text: string) =>
    card(
      <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb={0} role="status">
        {text}
      </Text>,
    )

  if (!token || phase === 'invalid') {
    return card(
      <>
        {notice(
          <>
            <Span fontWeight={600}>This invite link no longer works.</Span> Ask your team admin for a
            new one.
          </>,
        )}
        {connected === true && (
          <Button variant="outline" fullWidth fontWeight={600} onClick={() => navigate(home, { replace: true })}>
            Go to Varic
          </Button>
        )}
      </>,
    )
  }

  if (phase === 'refused') {
    return card(
      <>
        {notice(error)}
        {connected === true && (
          <Button variant="outline" fullWidth fontWeight={600} onClick={() => navigate(home, { replace: true })}>
            Go to Varic
          </Button>
        )}
      </>,
    )
  }

  if (phase === 'failed') {
    return card(
      <>
        <Text color={colors.riskOff} fontSize="13px" lineHeight="1.5" textAlign="center" mt="-8px" mb="20px" role="alert">
          {error}
        </Text>
        <Button
          variant="solid"
          fullWidth
          fontWeight={600}
          onClick={() => (invite && connected === true ? void accept(token) : load())}
        >
          Try again
        </Button>
      </>,
    )
  }

  if (phase === 'loading' || !invite) return status('Checking your invite…')

  const name = invite.workspace_name

  if (phase === 'joining') return status(`Joining ${name}…`)

  if (phase === 'wrongAccount') {
    return card(
      <>
        {notice(
          currentEmail ? (
            <>
              <Span fontWeight={600}>You’re signed in as {currentEmail}.</Span> This invite is for{' '}
              {invite.email}.
            </>
          ) : (
            <>
              <Span fontWeight={600}>This invite is for {invite.email}.</Span> You’re signed in with a
              different account.
            </>
          ),
        )}
        <Button variant="solid" fullWidth fontWeight={600} loading={busy} loadingText="Signing out…" onClick={signOut}>
          Sign out and continue
        </Button>
        <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="16px" mb={0}>
          <Link onClick={() => navigate(home)} fontWeight={600}>
            {currentEmail ? `Keep using ${currentEmail}` : 'Keep using this account'}
          </Link>
        </Text>
      </>,
    )
  }

  const isNew = !invite.has_account
  // The two rules the server is certain to refuse. Similarity to the address stays the
  // server's call: its message is the authority there.
  const meetsBasics = password.length >= 10 && !/^\d+$/.test(password)
  const inviter = invite.inviter_name
  return card(
    <>
      <Flex justify="center" align="center" gap="8px" mt="-8px" mb="16px">
        <KindBadge kind="cloud" />
        <Text textStyle="caption" color="fg.muted" truncate>{window.location.host}</Text>
      </Flex>
      <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px">
        Join {name}
      </Text>
      <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mb="24px">
        {isNew ? (
          inviter ? (
            <>
              <Span fontWeight={600}>{inviter}</Span> invited you to {name} on varic. Set a password to join.
            </>
          ) : (
            `You’ve been invited to ${name} on varic. Set a password to join.`
          )
        ) : inviter ? (
          <>
            <Span fontWeight={600}>{inviter}</Span> invited you to {name}. Sign in to join.
          </>
        ) : (
          `Sign in with your varic password to join ${name}.`
        )}
      </Text>
      {/* eslint-disable-next-line react/forbid-elements -- real submit boundary; no Form DS component */}
      <form onSubmit={join}>
        <Field label="Email" mb="16px">
          {/* No explicit id: <Field> mints one and wires label htmlFor + aria through
              context. Read-only, not disabled: it still submits to password managers. */}
          <Input
            type="email"
            value={invite.email}
            readOnly
            autoComplete="username"
            bg="bg.subtle"
            cursor="default"
            color={colors.text}
          />
        </Field>
        <Field label={isNew ? 'Create a password' : 'Password'} mb={isNew ? '10px' : '20px'}>
          <Input
            type="password"
            value={password}
            onChange={e => setPassword(e.target.value)}
            autoComplete={isNew ? 'new-password' : 'current-password'}
            autoFocus
            bg={colors.bg}
            color={colors.text}
          />
        </Field>
        {isNew && <PasswordRules password={password} email={invite.email} />}
        {error && (
          <Text color={colors.riskOff} fontSize="13px" mt={0} mb="12px" role="alert">
            {error}
          </Text>
        )}
        <Button
          type="submit"
          variant="solid"
          fullWidth
          fontWeight={600}
          overflow="hidden"
          loading={busy}
          loadingText={isNew ? 'Joining…' : 'Signing in…'}
          disabled={busy || !password || (isNew && !meetsBasics)}
        >
          {isNew ? (
            <Span minW={0} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
              Join {name}
            </Span>
          ) : (
            'Sign in & join'
          )}
        </Button>
      </form>
    </>,
  )
}
