import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Link, Logo, Text } from '@varic/ui'
import { colors } from '../design-system'
import { devtoolsService } from '../services/devtoolsService'
import { useCloudSessionControls } from '../auth/CloudSessionContext'
import { desktopDownloadUrl, extensionInstallUrl } from '../utils/webDistribution'
import { useOpenInApp } from '../hooks/useOpenInApp'
import { KindBadge } from '../components/WorkspaceKind'
import { pickActiveWorkspace } from '../utils/activeWorkspace'
import { connectUrl } from '../utils/openInApp'

/**
 * Where the browser stops. Signing in is the last thing the web deployment does for a
 * customer; the projects, their checkouts and their runners are on the desktop machine, so
 * this page hands over the two things that get them there and nothing else.
 *
 * "OPEN VARIC" FIRST, THEN THE INSTALL. This page used to offer only the download, on the
 * argument that it is reached by signing in rather than by a link, so there was "no
 * destination to hand over". The extension's connect page then shipped with an Open button
 * that fires a bare `varic://open` (the app comes to the front on its home), and two
 * signed-in landing pages disagreeing was a consistency cost with no benefit: a user who
 * already has the app landed here with no way in but the dock (R243 v3). It names this server
 * and the workspace this session is in, so the app opens on that Cloud workspace rather than on
 * this computer's: someone who has just accepted an invite lands in the team they joined.
 *
 * The card mirrors InvitePage's rather than DevToolsPage's placeholders: this is the last
 * screen of the sign-in flow, and it should look like the one before it.
 */
export default function GetVaricPage() {
  const navigate = useNavigate()
  const { markConnected } = useCloudSessionControls()
  // No auto-fire: nothing asked to be opened, so the scheme fires only on the press.
  const [workspace, setWorkspace] = useState<{ id: number; name: string } | null>(null)
  useEffect(() => {
    devtoolsService.listWorkspaces().then(list => setWorkspace(pickActiveWorkspace(list))).catch(() => {}) // the server alone is enough
  }, [])
  const { fire, settled } = useOpenInApp('', connectUrl(window.location.origin, undefined, workspace?.id))
  const [signingOut, setSigningOut] = useState(false)

  const handleSignOut = async () => {
    setSigningOut(true)
    try {
      await devtoolsService.logout()
    } catch {
      // A session that cannot be ended server-side is already unusable here; the point of
      // this control is reaching the login form as somebody else.
    }
    // markConnected(false) also clears the had-a-session breadcrumb, so a deliberate sign-out
    // is not greeted with "Your session ended." on the way back in.
    markConnected(false)
    navigate('/login', { replace: true })
  }

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        <Flex justify="center" align="center" gap="8px" mt="-8px" mb="16px">
          <KindBadge kind="cloud" />
          <Text textStyle="caption" color="fg.muted" truncate>{window.location.host}</Text>
        </Flex>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px" overflowWrap="anywhere">
          {workspace ? `You’re in ${workspace.name}` : 'You’re signed in'}
        </Text>
        <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="24px">
          Open it in the Varic app and sign in with the same email and password.
        </Text>
        <Button variant="solid" fullWidth fontWeight={600} onClick={fire}>
          Open varic
        </Button>
        <Button
          variant="outline"
          fullWidth
          fontWeight={600}
          mt="10px"
          onClick={() => window.open(desktopDownloadUrl(), '_blank', 'noopener')}
        >
          Download varic
        </Button>
        {/* Revealed, not rendered (R244): only once a press has gone unanswered for the
            settle window does the page say so. */}
        {settled && (
          <Text fontSize="12px" lineHeight="1.6" color="fg.muted" textAlign="center" mt="16px" mb={0}>
            Nothing opened? If your browser asked to open varic, allow it — or install the
            desktop app.
          </Text>
        )}
        <Text fontSize="13px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="16px" mb={0}>
          Marking up a website?{' '}
          <Link href={extensionInstallUrl()} fontWeight={600}>
            Get the Chrome extension
          </Link>
        </Text>
        <Text fontSize="12px" lineHeight="1.5" color="fg.muted" textAlign="center" mt="20px" mb={0}>
          <Link onClick={handleSignOut} fontWeight={600} opacity={signingOut ? 0.6 : 1}>
            {signingOut ? 'Signing out…' : 'Sign out'}
          </Link>
        </Text>
      </Box>
    </Flex>
  )
}
