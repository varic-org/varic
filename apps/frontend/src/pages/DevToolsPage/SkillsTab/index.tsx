import { Text } from '@varic/ui'
import { useActiveWorkspaceId } from '../../../hooks/useActiveWorkspaceId'
import SkillsManager from './SkillsManager'
import { PageSkeleton } from '../PageSkeleton'

// The workspace's skills: every workflow step in its projects can use them.
export default function SkillsTab() {
  const workspaceId = useActiveWorkspaceId()
  if (workspaceId === undefined) return <PageSkeleton />
  if (workspaceId === null) return <Text p="28px" color="fg.muted" role="status">No active workspace.</Text>
  return <SkillsManager key={workspaceId} workspaceId={workspaceId} />
}
