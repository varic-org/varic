// Where repositories come from: the workspace's GitHub, connected in Integrations. A link, no key.
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { useCodeHost } from '../../../hooks/useCodeHost'
import { CARD } from './SettingRow'

export const REPOS_IN_INTEGRATIONS = 'Repositories are connected in Integrations'

export function GitHubLinkRow({ workspaceId }: { workspaceId: number }) {
  const navigate = useNavigate()
  const { host } = useCodeHost('github', workspaceId, true, false)
  const sentence = !host ? '' : host.connected ? `Connected as ${host.login}` : 'GitHub isn’t connected yet.'
  return (
    <Box {...CARD} role="group" aria-label={REPOS_IN_INTEGRATIONS}>
      <Flex align="center" gap="12px">
        <VendorMark id="github" />
        <Box flex="1" minW="0">
          <Text fontWeight={600} fontSize="15px">{REPOS_IN_INTEGRATIONS}</Text>
          <Text fontSize="12.5px" color={host?.connected ? 'success.solid' : 'fg.muted'}>{sentence}</Text>
        </Box>
        <Button size="sm" variant="outline" onClick={() => navigate('/devtools?tab=integrations&section=github')}>
          Open Integrations
        </Button>
      </Flex>
    </Box>
  )
}
