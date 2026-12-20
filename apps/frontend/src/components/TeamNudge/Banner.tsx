import { useLocation, useNavigate } from 'react-router-dom'
import { Button, Flex, Span, Text } from '@varic/ui'
import { NEW_CLOUD_WORKSPACE_PATH } from '../WorkspaceSwitcher'
import { Faces } from './faces'
import { bannerLater, useNudges } from './store'

/** The line under the header on every tab of a Local workspace, until there is a Cloud one. */
export function TeamBanner() {
  const { banner } = useNudges()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  if (!banner || !pathname.startsWith('/devtools')) return null
  return (
    <Flex role="region" aria-label="Bring your team" align="center" gap="12px" px="28px" py="7px" flexShrink={0}
      bg="accent.subtle" borderBottom="1px solid" borderColor="border.default">
      <Faces size={22} />
      <Text textStyle="body" flex="1" minW="0">
        <Span fontWeight={700}>Bring everyone together.</Span> One shared space where your team and AI agents work side by side.
      </Text>
      <Button size="sm" flexShrink={0} onClick={() => navigate(NEW_CLOUD_WORKSPACE_PATH)}>Bring my team</Button>
      <Button variant="ghost" size="sm" flexShrink={0} onClick={bannerLater}>Later</Button>
    </Flex>
  )
}
