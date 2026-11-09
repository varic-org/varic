import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { devtoolsService } from '../services/devtoolsService'
import { Box, Button, Field, Flex, Input, Link, Logo, Span, Text } from '@varic/ui'
import { colors } from '../design-system'
import { useCloudSessionControls } from '../auth/CloudSessionContext'

import { safeNext, signupHref } from '../utils/signupHref'
import { isPlainBrowserHost } from '../utils/plainBrowser'

// Re-exported: Signup, VerifyEmail and Onboarding import it from here.
export { safeNext }

export default function LoginPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dismissed, setDismissed] = useState(false)
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { markConnected } = useCloudSessionControls()

  // Unknown/malformed reason falls through to the neutral copy.
  const expiredArrival = searchParams.get('reason') === 'expired'
  // A failed attempt produces a newer, more specific message — it wins over the notice.
  const expired = expiredArrival && !dismissed
  // Arrived from a GitHub callback in a browser nobody was signed in to (Connect GitHub from
  // the desktop app opens GitHub in the system browser). WHICH account matters here and
  // nowhere else on this page: the connection completes only for the one that started it.
  const finishingGitHub = safeNext(searchParams.get('next'), window.location.origin)
    .split(/[?#]/)[0] === '/github/finish'

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      // Normalise before the wire: the server matches case-insensitively, but a
      // trailing space from an autofill or a copy-paste would still miss.
      await devtoolsService.login(email.trim().toLowerCase(), password)
      // The gate's answer just changed and nothing reloads the page — tell it directly,
      // or it redirects straight back here on a stale `false`.
      markConnected(true)
      navigate(safeNext(searchParams.get('next'), window.location.origin), { replace: true })
    } catch {
      // Deliberately one message for both halves. Naming which one was wrong turns
      // this form into an oracle for which addresses have accounts.
      setError("That email and password don't match an account.")
      setDismissed(true)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        {(finishingGitHub || !expiredArrival) && (
          <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb="24px">
            {finishingGitHub
              ? 'Sign in to finish connecting GitHub — use the account you use in the app.'
              : 'Sign in to connect Varic to your account.'}
          </Text>
        )}
        {expired && (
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
              <Span fontWeight={600}>Your session ended.</Span> Sign in again to continue.
            </Text>
          </Box>
        )}
        {/* eslint-disable-next-line react/forbid-elements -- real submit boundary; no Form DS component */}
        <form onSubmit={handleSubmit}>
          <Field label="Email" mb="16px">
            {/* No explicit id: <Field> mints one and wires label htmlFor + aria through
                context, and an id passed here would override it and orphan the label. */}
            <Input
              type="email"
              inputMode="email"
              required
              value={email}
              onChange={e => setEmail(e.target.value)}
              autoComplete="email"
              autoFocus
              bg={colors.bg}
              color={colors.text}
            />
          </Field>
          <Field label="Password" mb="20px">
            <Input
              type="password"
              required
              value={password}
              onChange={e => setPassword(e.target.value)}
              autoComplete="current-password"
              bg={colors.bg}
              color={colors.text}
            />
          </Field>
          {error && (
            <Text color={colors.riskOff} fontSize="13px" mt={0} mb="12px" role="alert">
              {error}
            </Text>
          )}
          <Button
            type="submit"
            variant="solid"
            loading={loading}
            loadingText="Signing in..."
            disabled={loading || !email.trim() || !password.trim()}
            fullWidth
            fontWeight={600}
          >
            Sign in
          </Button>
        </form>
        {/* Without this the sign-up flow is only reachable by typing the URL, which
            makes it effectively unshipped. */}
        <Text fontSize="13px" color="fg.muted" textAlign="center" mt="16px">
          New to varic?{' '}
          <Link
            href={signupHref(searchParams.get('next'), window.location.origin)}
            color="accent.solid"
            fontWeight={600}
          >
            Create an account
          </Link>
        </Text>
        {isPlainBrowserHost() && (
          <Text fontSize="12px" color="fg.muted" textAlign="center" mt="8px" mb={0}>
            <Link href="/download" color="accent.solid" fontWeight={600}>
              Get the desktop app
            </Link>
          </Text>
        )}
      </Box>
    </Flex>
  )
}
