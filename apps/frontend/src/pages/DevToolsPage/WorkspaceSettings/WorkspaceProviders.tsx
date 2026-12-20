// Settings › AI providers: THE one place the workspace's AI accounts live. One card per provider
// (`ProviderList` holders mode). A personal workspace's keys stay on this computer; a team
// workspace's are the team's, on its Varic server.
import { Flex, Skeleton, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { ProviderList } from '../../../components/ConnectProvider'
import { isHeld } from '../../../components/ConnectProvider/target'
import { useWorkspaceHolders } from '../../../components/ConnectProvider/holders'
import { PROVIDERS } from '../../../providers/registry'

const BANNER = { role: 'status', align: 'center', gap: '10px', px: '14px', py: '10px', borderRadius: '10px', borderWidth: '1px',
  fontSize: '13px' } as const

export function WorkspaceProviders({ workspaceId, workspaceName, app, open }: {
  workspaceId: number
  workspaceName: string
  /** A personal workspace on this computer. */
  app: boolean
  /** The card opened on its models (`?open=endpoint`). */
  open?: string
}) {
  const { holders, ws, named, local } = useWorkspaceHolders(workspaceId, app, workspaceName)
  const ready = holders.every(h => h.target.ready || h.unknown)
  const none = ready && !!local && !local.error && PROVIDERS.every(p => holders.every(h => !isHeld(h.target.held(p.id))))

  return (
    <Flex direction="column" gap="12px" maxW="1000px">
      {!named ? <Skeleton h="40px" maxW="640px" mb="8px" borderRadius="8px" /> : <Text fontSize="13.5px" lineHeight="1.5" color="fg.muted" maxW="640px" mb="8px">
        {app ? 'Keys connected here stay on this computer.'
          : <>One key the whole team and its agents use, billed to {ws}.</>}
      </Text>}
      {none && <Flex {...BANNER} borderColor="warning.solid/30" bg="warning.subtle" color="warning.solid">
        <TriangleAlert size={14} />Nothing connected yet. AI Chat and agents can’t run until you connect one provider.</Flex>}
      <ProviderList scope={{ workspaceId }} holders={{ list: holders, workspace: ws }} open={open} />
    </Flex>
  )
}
