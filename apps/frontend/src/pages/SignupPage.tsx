import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Button, Code, Field, Flex, Input, Logo, Span, Text } from '@varic/ui'
import { colors } from '../design-system'
import { devtoolsService } from '../services/devtoolsService'
import type { SignupResult } from '../services/devtoolsService'
import { useCloudSessionControls } from '../auth/CloudSessionContext'
import { loginHref, nextParam, safeNext, workspaceNameFrom } from '../utils/signupHref'
import { KindBadge } from '../components/WorkspaceKind'
import { extractError } from '../utils/apiError'
import { PasswordRules } from '../components/PasswordRules'

const INVITE_ONLY = 'This server is invite-only. Ask an admin for an invite link.'

export default function SignupPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Set only on the dev-bypass path: the account exists and we hold a code that is
  // shown nowhere else, so the flow pauses here instead of navigating past it.
  const [created, setCreated] = useState<SignupResult | null>(null)
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { markConnected } = useCloudSessionControls()

  // Invite links land here with the token in the URL. `invite` is the shorter form a mail
  // template is likely to carry; `invite_token` matches the wire field. Accept both.
  const inviteToken = searchParams.get('invite_token') ?? searchParams.get('invite')
  // The workspace this account is being made for. An invitation already names one.
  const workspace = inviteToken ? '' : workspaceNameFrom(searchParams.get('workspace'))
  const dest = safeNext(searchParams.get('next'), window.location.origin)

  const toVerify = (out: SignupResult) => navigate(`/verify-email?next=${nextParam(dest)}`,
    { replace: true, state: { email: out.email, workspace, devCode: out.dev_code } })

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    let out: SignupResult
    try {
      out = await devtoolsService.signup(email.trim(), password, inviteToken ?? undefined, workspace || undefined)
    } catch (err) {
      const code = (err as { response?: { data?: { code?: unknown } } })?.response?.data?.code
      setError(code === 'invite_required' ? INVITE_ONLY : extractError(err))
      setLoading(false)
      return
    }

    // Signup creates the account but NOT a session, and /verify-email/ is session-authed —
    // arriving there signed out would 401 straight back to the login screen. Sign in with
    // the address the server stored, not the raw input: it is the canonical form login
    // matches on.
    try {
      await devtoolsService.login(out.email, password)
      markConnected(true)
    } catch {
      // The account is real; only the session failed. Send them to the form that can fix
      // that, with the verification step preserved as the destination.
      // The caller's own destination rides along inside it.
      navigate(`/login?next=${nextParam(`/verify-email?next=${nextParam(dest)}`)}`, { replace: true })
      return
    } finally {
      setLoading(false)
    }

    if (out.dev_code) {
      setCreated(out)
      return
    }
    // The field exists because a deployment can turn verification off; honour it rather
    // than parking a verified user on a page with nothing to do.
    // Straight to the projects list, not /onboarding: signup now mints the account's own
    // workspace, so the create-or-join fork has nothing left to ask and the page would
    // only flash "Checking your workspaces…" before self-completing. `next` rides along
    // to /verify-email so a deep link survives the detour.
    if (out.verification_required) toVerify(out)
    else navigate(dest, { replace: true })
  }

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>

        {created ? (
          <>
            <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb="20px">
              Account created for <Span color="fg.default" fontWeight={600}>{created.email}</Span>.
            </Text>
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
                <Code variant="subtle" color="fg.default" fontWeight={600}>{created.dev_code}</Code>
              </Text>
            </Box>
            <Button
              variant="solid"
              fullWidth
              fontWeight={600}
              onClick={() => toVerify(created)}
            >
              Continue
            </Button>
          </>
        ) : (
          <>
            {workspace ? (
              <Box mt="-8px" mb="24px">
                <Flex justify="center" align="center" gap="8px" mb="16px">
                  <KindBadge kind="cloud" />
                  <Text textStyle="caption" color="fg.muted" truncate>{window.location.host}</Text>
                </Flex>
                <Text as="h1" textStyle="h3" textAlign="center">Create your account</Text>
                <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="4px" overflowWrap="anywhere">
                  So your team can join <Span color="fg.default" fontWeight={600}>{workspace}</Span> and work together
                  in one space.
                </Text>
              </Box>
            ) : (
              <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="-8px" mb="24px">
                Create your Varic account.
              </Text>
            )}
            {/* eslint-disable-next-line react/forbid-elements -- real submit boundary; no Form DS component */}
            <form onSubmit={handleSubmit}>
              <Field label="Email" mb="16px">
                {/* No explicit id: <Field> mints one and wires label htmlFor + aria through
                    context, and an id passed here would override it and orphan the label. */}
                <Input
                  type="email"
                  value={email}
                  onChange={e => setEmail(e.target.value)}
                  autoComplete="email"
                  autoFocus
                  bg={colors.bg}
                  color={colors.text}
                />
              </Field>
              <Field label="Password" mb="10px">
                <Input
                  type="password"
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  autoComplete="new-password"
                  bg={colors.bg}
                  color={colors.text}
                />
              </Field>
              <PasswordRules password={password} email={email} />
              {error && (
                <Text color={colors.riskOff} fontSize="13px" mt={0} mb="12px" role="alert">
                  {error}
                </Text>
              )}
              <Button
                type="submit"
                variant="solid"
                loading={loading}
                loadingText="Creating account..."
                disabled={loading || !email.trim() || !password}
                fullWidth
                fontWeight={600}
              >
                Create account
              </Button>
            </form>
            <Button variant="outline" fullWidth mt="12px"
              onClick={() => navigate(loginHref({ next: dest, invite: inviteToken ?? '', workspace }))}>
              Already have an account? Sign in
            </Button>
          </>
        )}
      </Box>
    </Flex>
  )
}
