import { Button, Flex, Text } from '@varic/ui'
import { isAppBackendHost } from '../../utils/runnerStatus'

export function EmptyState({ onNewProject }: { onNewProject: () => void }) {
  return (
    <Flex direction="column" align="center" justify="center" minH="400px" gap="16px">
      <Text textStyle="h2">No projects yet</Text>
      <Text textStyle="bodySmall" color="fg.muted">
        {isAppBackendHost() ? 'Add a folder from this computer to start.' : 'Add a repository your team works on.'}
      </Text>
      <Button onClick={onNewProject} mt="8px">+ New project</Button>
    </Flex>
  )
}
