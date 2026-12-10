// The capability pane: what the content area shows outside a room. One function for both
// rails — the workspace's panels when no project is open, the project's when one is.
// A plain function, like renderShell, so the tree it returns is the one shell.tsx built inline.

import { Box, Flex } from '@varic/ui'
import ProjectsPage from '../ProjectsPage'
import HowToRunTab from './HowToRunTab'
import SettingsTab from './SettingsTab'
import AgentsLocalTab from './AgentsLocalTab'
import WorkflowsTab from './WorkflowsTab'
import SkillsTab from './SkillsTab'
import IntegrationsTab from './IntegrationsTab'
import Home from './Home'
import WorkspaceBoxes from './WorkspaceBoxes'
import WorkspaceSettings from './WorkspaceSettings'
import TeamTab from './TeamTab'
import HostedTab from './HostedTab'
import { hostedTabPath } from './hostedTabs'
import { hasCloudAccount } from '../../auth/useCloudAccount'
import type { ShellArgs } from './shellTypes'

type PanelArgs = Pick<ShellArgs,
  'capabilityTab' | 'projectId' | 'chatTabEl' | 'planPaneEl' | 'visibleStreams' | 'openRoomConversation'
  | 'setPendingFreshChat' | 'fetchStreams' | 'setActionError' | 'isLocal' | 'needsModel' | 'selectCapability'
  | 'runParam' | 'searchParams'>

function renderCapabilityPanel(a: PanelArgs) {
  const { capabilityTab: tab, projectId } = a
  const section = a.searchParams.get('section') ?? undefined
  // In the desktop app the team's own pages are the Varic server's (hostedTabs.ts).
  const hosted = hasCloudAccount() ? hostedTabPath(tab, section) : null
  return (
    <>
      {/* AI Chat, on both rails: the SAME chat element a room renders, with `streamId` null
          (renderChatTab derives that from selectedStream). None of the stream furniture comes
          with it: no room bar, no Chat|Board, no Changes. The plan pane does, because a Plan
          turn produces a plan. */}
      {tab === 'chat' && (
        <Box flex="1" minHeight="0" display="flex" flexDirection="column">
          <Flex direction="row" flex="1" minHeight="0" minW="0">
            <Box key="chat" flex="1" minW="0" minHeight="0" display="flex" flexDirection="column">
              {a.chatTabEl}
            </Box>
            {a.planPaneEl}
          </Flex>
        </Box>
      )}
      {projectId === null && hosted ? <HostedTab key={hosted} path={hosted} /> : projectId === null ? (
        <>
          {/* Every agent the person can see: the list is not filtered by a project here. */}
          {tab === 'agents' && <AgentsLocalTab key={0} projectId={0} />}
          {tab === 'projects' && <ProjectsPage embedded />}
          {tab === 'skills' && <SkillsTab />}
          {tab === 'integrations' && <IntegrationsTab projectId={null} isLocal={a.isLocal} initialSection={section} />}
          {tab === 'runner' && <WorkspaceBoxes />}
          {tab === 'team' && <TeamTab />}
          {tab === 'settings' && (
            <WorkspaceSettings initialSection={section} />
          )}
        </>
      ) : (
        <>
          {tab === 'streams' && (
            <Home
              projectId={projectId}
              streams={a.visibleStreams}
              onOpenStream={(id, convId) => a.openRoomConversation(id, convId)}
              onNewChatInStream={(id) => { a.setPendingFreshChat(true); a.openRoomConversation(id) }}
              onStreamsChanged={a.fetchStreams}
              onActionError={a.setActionError}
            />
          )}
          {tab === 'setup' && (
            <HowToRunTab key={projectId} projectId={projectId} isLocal={a.isLocal} needsModel={a.needsModel}
              onChooseAI={() => a.selectCapability('settings', 'providers')} />
          )}
          {tab === 'workflows' && <WorkflowsTab projectId={projectId} isLocal={a.isLocal} initialRunId={a.runParam} />}
          {tab === 'settings' && (
            <SettingsTab projectId={projectId} isLocal={a.isLocal} initialSection={section}
              open={a.searchParams.get('open') ?? undefined} />
          )}
        </>
      )}
    </>
  )
}

export { renderCapabilityPanel }
