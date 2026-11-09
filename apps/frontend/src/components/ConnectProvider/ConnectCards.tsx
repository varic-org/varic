// The connect dialog's body (`useConnectProvider`): the same provider cards as Settings › AI
// providers, scoped to the caller. A workspace's: its lines ("Everyone in <ws>" and, in the app,
// "Only me"). A project's: its own line first ("This project"), then the workspace's, under the
// line naming what it falls back to -- as its Settings › AI reads.
import { Flex } from '@varic/ui'
import type { ProviderId } from '../../providers/types'
import { useActiveWorkspace } from '../../hooks/useActiveWorkspaceId'
import { hostWhere } from '../../hooks/useTeamRows'
import { isAppBackendHost } from '../../utils/runnerStatus'
import { ProviderList } from './ProviderList'
import { projectHolder, useWorkspaceHolders } from './holders'
import type { ProviderTarget } from './target'
import { WorkspaceFallback } from './WorkspaceFallback'

export function ConnectCards({ scope, target, only, onChange }: {
  scope: { projectId: number } | { workspaceId: number }
  /** The caller's own scope, read (a project's line holds it). */
  target: ProviderTarget | null
  only?: string[]
  onChange: (id: ProviderId) => void
}) {
  const active = useActiveWorkspace()
  const project = 'projectId' in scope ? scope.projectId : null
  const workspaceId = project === null ? (scope as { workspaceId: number }).workspaceId : active?.id ?? null
  const ws = useWorkspaceHolders(workspaceId, hostWhere() === 'app', active?.name ?? '')
  const local = isAppBackendHost()
  // A cloud project's runs never spend just-me keys: that line connects, but is never "In use".
  const lines = ws.holders.map(h => (project !== null && !local && h.who === 'mine' ? { ...h, spent: false } : h))
  const list = project !== null && target ? [projectHolder(project, target, local), ...lines] : lines
  return <Flex direction="column" gap="12px">
    {project !== null && <WorkspaceFallback isLocal={local} holders={ws.holders} link={false} />}
    <ProviderList scope={scope} holders={{ list, workspace: ws.ws }} only={only} onChange={onChange} />
  </Flex>
}
