import { Box, Flex, Text, Button } from '@varic/ui'
import { FolderPlus } from '@varic/ui/icons'

interface EmptyStateProps {
  onNewProject: () => void
}

export function EmptyState({ onNewProject }: EmptyStateProps) {
  return (
    <Flex
      direction="column"
      align="center"
      justify="center"
      minH="400px"
      gap="16px"
    >
      <Box color="fg.muted" lineHeight="0">
        <FolderPlus size={48} strokeWidth={1.5} />
      </Box>
      <Text textStyle="h2">No projects yet</Text>
      <Text textStyle="bodySmall" color="fg.muted">
        Create your first project to get started
      </Text>
      <Button onClick={onNewProject} mt="8px">
        + New Project
      </Button>
    </Flex>
  )
}
