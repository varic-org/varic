import { useEffect, useRef } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, Link, Logo, Text } from '@varic/ui'
import { colors } from '../design-system'
import { useOpenInApp } from '../hooks/useOpenInApp'
import { displayableOrigin, displayableRun } from '../utils/openInApp'
import { isCloudWindowHost, isDistributionOnlyHost } from '../utils/runnerStatus'
import { desktopDownloadUrl } from '../utils/webDistribution'

/**
 * The interstitial between a web link and the desktop app. Fire the scheme on arrival, keep a
 * gesture-backed "Open varic" button for browsers that only honour a click, and reveal the
 * fallback once the settle window says nothing opened. Why a timer is the only signal, and why
 * the query goes through untouched: utils/openInApp.ts.
 */

// Forwarding stays verbatim (the desktop is the boundary, R244); DISPLAY is a separate
// decision, because a signed-out first-party page must not print a stranger's sentence. An
// origin or run that is not in the parser's exact shape is left out of the line, not shown.
function destination(params: URLSearchParams): string | null {
  if (params.get('tab') === 'settings' && params.get('section') === 'siteorigins') {
    const origin = displayableOrigin(params.get('origin'))
    return origin
      ? `Taking you to Settings › Site origins with ${origin} ready to claim.`
      : 'Taking you to Settings › Site origins.'
  }
  if (params.get('tab') === 'agents' && displayableRun(params.get('turn'))) return 'Taking you to the agent that ran this build.'
  const run = displayableRun(params.get('run'))
  return run ? `Taking you to Workflows, run #${run}.` : null
}

export default function OpenInAppPage() {
  // A CONSENT WINDOW THAT ENDED UP HERE, inside the app. An OLD desktop shell still opens
  // GitHub as a child window of the cloud view, and a desktop-flagged callback ends on /open —
  // which on a host that IS the app redirects to the app: a second copy beside the page that
  // is polling for the grant. Its job is done, so it closes. Only in the cloud view: in an
  // ordinary browser this page has a scheme to fire. Checked HERE, in a component that calls
  // no hook, so the early return cannot make one conditional.
  if (isCloudWindowHost() && window.opener && window.opener !== window) {
    window.close()
    return null
  }
  return <OpenInApp />
}

function OpenInApp() {
  const [params] = useSearchParams()
  const query = params.toString()
  const { fire, settled } = useOpenInApp(query)

  // On a host that IS the app, there is nothing to hand off to — go straight there. This
  // also makes the link safe to paste anywhere: it resolves to the right thing on both.
  const inApp = !isDistributionOnlyHost()

  // FIRE ONCE PER PAGE LOAD. React.StrictMode double-invokes this effect in development, and
  // "re-asking the OS is idempotent" turned out to be false the moment a handler was
  // installed: Chrome shows its "Open varic?" dialog once per fire, so two appeared.
  // A ref survives StrictMode's simulated unmount/remount (state and refs are preserved),
  // so it latches the mount's auto-fire without touching the gesture-backed button below.
  const autoFired = useRef(false)
  useEffect(() => {
    if (inApp || autoFired.current) return
    autoFired.current = true
    fire()
  }, [inApp, fire])

  if (inApp) return <Navigate to={`/devtools${query ? `?${query}` : ''}`} replace />

  const where = destination(params)

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px">
          {settled ? 'Still here?' : 'Opening varic…'}
        </Text>
        <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb={where ? '8px' : '24px'}>
          {settled
            ? 'If your browser asked to open varic, allow it — or install the app below.'
            : 'If your browser asks, allow it to open varic.'}
        </Text>
        {where && (
          <Text fontSize="12px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="24px">
            {where}
          </Text>
        )}
        <Button variant="solid" fullWidth fontWeight={600} onClick={fire}>
          Open varic
        </Button>
        {/* Revealed rather than rendered from the start: showing "don't have it?" beside a
            launch that is still in flight reads as a failure the user has not had yet. */}
        {settled && (
          <>
            <Button
              variant="outline"
              fullWidth
              fontWeight={600}
              mt="12px"
              onClick={() => window.open(desktopDownloadUrl(), '_blank', 'noopener')}
            >
              Download varic
            </Button>
            <Text fontSize="12px" lineHeight="1.6" color="fg.muted" textAlign="center" mt="16px" mb={0}>
              Nothing opened? Install the desktop app, or{' '}
              <Link onClick={fire} fontWeight={600}>
                try again
              </Link>
              .
            </Text>
          </>
        )}
      </Box>
    </Flex>
  )
}
