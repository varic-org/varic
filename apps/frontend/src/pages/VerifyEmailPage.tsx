import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Button, Code, Field, Flex, Input, Link, Logo, Span, Text } from '@varic/ui'
import { KindBadge } from '../components/WorkspaceKind'
import { colors } from '../design-system'
import { devtoolsService } from '../services/devtoolsService'
import { extractError } from '../utils/apiError'
import { loginHref, safeNext } from '../utils/signupHref'

const RESEND_COOLDOWN_S = 60

export default function VerifyEmailPage() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()
  const token = searchParams.get('token')
  // Read once: it is a dependency of `verify`, and the params object identity is not stable.
  const nextParam = searchParams.get('next')

  // Signup hands the dev-bypass code over in router state so the field is already filled
  // on arrival — in dev this is the only place the code is visible.
  // The address and the workspace's name come the same way; a reload has neither.
  const handed = location.state as { devCode?: string; email?: string; workspace?: string } | null
  const handedCode = handed?.devCode ?? null
  const sentTo = handed?.email ?? ''
  const workspace = handed?.workspace ?? ''

  const [code, setCode] = useState(handedCode ?? '')
  const [devCode, setDevCode] = useState<string | null>(handedCode)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [resending, setResending] = useState(false)
  const [resendIn, setResendIn] = useState(0)
  // A link that fails is its own state, not just an error string: the token in the URL is
  // spent or superseded, so the remedy is a new code — never retrying the same link.
  const [linkFailed, setLinkFailed] = useState(false)
  const [checkingLink, setCheckingLink] = useState(!!token)

  const verify = useCallback(
    async (payload: { code?: string; token?: string }) => {
      setError(null)
      setNotice(null)
      try {
        // Both verify endpoints are session-authed, and django-ninja's SessionAuth checks
        // CSRF — but the sealed desktop session rehydrates the sessionid without a
        // csrftoken, so a browser opening the emailed link cold can have a valid session and
        // no token. A safe read seeds the pair; skipping this is a 403 on the first POST.
        await devtoolsService.seedCsrf()
        await devtoolsService.verifyEmail(payload)
        // The account already owns a workspace (minted at signup), so /onboarding would
        // only flash "Checking your workspaces…" on its way to the same place.
        navigate(safeNext(nextParam, window.location.origin), { replace: true })
        return true
      } catch (err) {
        // A 401 here is handled by the axios interceptor, which round-trips through /login
        // with `next` — pathname AND search — so the token survives the detour.
        setError(extractError(err))
        return false
      }
    },
    [navigate, nextParam],
  )

  const attempted = useRef<string | null>(null)

  useEffect(() => {
    if (!token) return
    let alive = true
    // StrictMode mounts effects twice. The backend caps attempts at 10 and counts every
    // miss, so a duplicate POST would spend a real attempt on the same token.
    if (attempted.current === token) return
    attempted.current = token
    void verify({ token }).then(ok => {
      if (!alive) return
      setCheckingLink(false)
      if (!ok) setLinkFailed(true)
    })
    return () => {
      alive = false
    }
  }, [token, verify])

  useEffect(() => {
    if (resendIn <= 0) return
    const t = setTimeout(() => setResendIn(s => s - 1), 1000)
    return () => clearTimeout(t)
  }, [resendIn])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    await verify({ code })
    setSubmitting(false)
  }

  const handleResend = async () => {
    setError(null)
    setNotice(null)
    setResending(true)
    try {
      await devtoolsService.seedCsrf()
      const out = await devtoolsService.resendVerification()
      setResendIn(RESEND_COOLDOWN_S)
      // The old token is now dead, so the failed-link banner is stale — clear it or the
      // screen keeps blaming a link the user has already replaced.
      setLinkFailed(false)
      if (out.dev_code) {
        setDevCode(out.dev_code)
        setCode(out.dev_code)
        setNotice('A new code was issued.')
      } else {
        setDevCode(null)
        setNotice(`A new code is on its way to ${out.email}.`)
      }
    } catch (err) {
      setError(extractError(err))
    } finally {
      setResending(false)
    }
  }

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>

        {checkingLink ? (
          <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb={0} role="status">
            Verifying your link...
          </Text>
        ) : (
          <>
            {linkFailed ? (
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
                  <Span fontWeight={600}>That link no longer works.</Span> It may have expired or
                  already been used. Enter the code below, or send yourself a new one.
                </Text>
              </Box>
            ) : (
              <Box mt="-8px" mb="24px" textAlign="center">
                {sentTo && workspace && <>
                  <Flex justify="center" align="center" gap="8px" mb="16px">
                    <KindBadge kind="cloud" />
                    <Text textStyle="caption" color="fg.muted" truncate>{window.location.host}</Text>
                  </Flex>
                  <Text as="h1" textStyle="h3" mb="4px">Check your email</Text>
                </>}
                <Text fontSize="13px" lineHeight="1.5" color="fg.muted" overflowWrap="anywhere">
                  {sentTo && workspace ? (
                    <>Enter the 6-digit code we sent to {sentTo}. Then{' '}
                      <Span color="fg.default" fontWeight={600}>{workspace}</Span> is ready.</>
                  ) : 'Enter the 6-digit code we sent to your email address.'}
                </Text>
              </Box>
            )}

            {devCode && (
              <Box
                bg={colors.sectionBg}
                border={`1px solid ${colors.border}`}
                borderRadius="6px"
                px="12px"
                py="10px"
                mb="20px"
              >
                <Text fontSize="12px" lineHeight="1.6" color="fg.muted">
                  Development-only code, shown because no mail provider is configured:{' '}
                  <Code variant="subtle" color="fg.default" fontWeight={600}>{devCode}</Code>
                </Text>
              </Box>
            )}

            {/* eslint-disable-next-line react/forbid-elements -- real submit boundary; no Form DS component */}
            <form onSubmit={handleSubmit}>
              <Field label="Verification code" mb="20px">
                {/* No explicit id: <Field> mints one and wires label htmlFor + aria through
                    context, and an id passed here would override it and orphan the label. */}
                <Input
                  type="text"
                  inputMode="numeric"
                  maxLength={12}
                  // Whitespace only is stripped, not non-digits: a mailed code is always 6
                  // digits, but VARIC_DEV_EMAIL_CODE is an arbitrary developer-set string
                  // (column max 12) and this page is the only way to finish signup locally —
                  // a digits-only mask would make a code like "dev1" untypable. Stripping
                  // whitespace still saves a pasted "123 456" from burning an attempt.
                  value={code}
                  onChange={e => setCode(e.target.value.replace(/\s+/g, '').slice(0, 12))}
                  autoComplete="one-time-code"
                  autoFocus
                  textAlign="center"
                  fontSize="18px"
                  letterSpacing="0.28em"
                  bg={colors.bg}
                  color={colors.text}
                />
              </Field>
              {error && (
                <Text color={colors.riskOff} fontSize="13px" mt={0} mb="12px" role="alert">
                  {error}
                </Text>
              )}
              {notice && !error && (
                <Text color="fg.muted" fontSize="13px" mt={0} mb="12px" role="status">
                  {notice}
                </Text>
              )}
              <Button
                type="submit"
                variant="solid"
                loading={submitting}
                loadingText="Verifying..."
                disabled={submitting || code.length === 0}
                fullWidth
                fontWeight={600}
              >
                {workspace ? <Text as="span" color="inherit" truncate>Open {workspace}</Text> : 'Verify email'}
              </Button>
            </form>

            <Flex justify="center" mt="16px">
              <Button
                variant="ghost"
                size="sm"
                loading={resending}
                loadingText="Sending..."
                disabled={resending || resendIn > 0}
                onClick={handleResend}
              >
                {resendIn > 0 ? `Resend code in ${resendIn}s` : 'Resend code'}
              </Button>
            </Flex>

            <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="12px" mb={0}>
              <Link onClick={() => navigate(loginHref({ next: safeNext(nextParam, window.location.origin) }))} fontWeight={600}>
                Back to sign in
              </Link>
            </Text>
          </>
        )}
      </Box>
    </Flex>
  )
}
