// The capability pane: what the content area shows outside a workstream. One function for both
// rails — the workspace's panels when no project is open, the project's when one is.
// A plain function, like renderShell.

import { Box } from '@varic/ui'
import ProjectsPage from '../ProjectsPage'
import HowToRunTab from './HowToRunTab'
import SettingsTab from './SettingsTab'
import AgentsLocalTab from './AgentsLocalTab'
import WorkflowsTab from './WorkflowsTab'
import SkillsTab from './SkillsTab'
import IntegrationsTab from './IntegrationsTab'
import { NoWorkstreams } from './WorkstreamChat/NoWorkstreams'
import WorkspaceBoxes from './WorkspaceBoxes'
import WorkspaceSettings from './WorkspaceSettings'
import TeamTab from './TeamTab'
import { isAppBackendHost } from '../../utils/runnerStatus'
import type { ShellArgs } from './shellTypes'

type PanelArgs = Pick<ShellArgs,
  'capabilityTab' | 'projectId' | 'chatTabEl' | 'streams' | 'streamsReady' | 'selectStream'
  | 'fetchStreams' | 'isLocal' | 'needsModel' | 'selectCapability' | 'runParam' | 'searchParams'>

function renderCapabilityPanel(a: PanelArgs) {
  const { capabilityTab: tab, projectId } = a
  const section = a.searchParams.get('section') ?? undefined
  // A workspace on this computer has no team: no people, no workers to manage.
  const team = !isAppBackendHost()
  return (
    <>
      {/* AI Chat, on both rails. */}
      {tab === 'chat' && (
        <Box flex="1" minW="0" minHeight="0" display="flex" flexDirection="column">
          {a.chatTabEl}
        </Box>
      )}
      {projectId === null ? (
        <>
          {/* Every agent the person can see: the list is not filtered by a project here. */}
          {tab === 'agents' && <AgentsLocalTab key={0} projectId={0} />}
          {tab === 'projects' && <ProjectsPage embedded />}
          {tab === 'skills' && <SkillsTab />}
          {tab === 'integrations' && <IntegrationsTab projectId={null} isLocal={a.isLocal} initialSection={section} />}
          {tab === 'runner' && team && <WorkspaceBoxes />}
          {tab === 'team' && team && <TeamTab />}
          {tab === 'settings' && (
            <WorkspaceSettings initialSection={section} />
          )}
        </>
      ) : (
        <>
          {/* With a workstream the tab opens one: this is drawn only once it is known there is none. */}
          {tab === 'streams' && a.streamsReady && a.streams.length === 0 && (
            <NoWorkstreams projectId={projectId} onCreated={(id) => { void a.fetchStreams().then(() => a.selectStream(id)) }} />
          )}
          {tab === 'setup' && (
            <HowToRunTab key={projectId} projectId={projectId} isLocal={a.isLocal} needsModel={a.needsModel}
              onChooseAI={() => a.selectCapability('settings', 'providers')} />
          )}
          {tab === 'workflows' && <WorkflowsTab projectId={projectId} isLocal={a.isLocal} initialRunId={a.runParam} />}
          {tab === 'settings' && (
            <SettingsTab key={projectId} projectId={projectId} isLocal={a.isLocal} initialSection={section}
              open={a.searchParams.get('open') ?? undefined} />
          )}
        </>
      )}
    </>
  )
}

export { renderCapabilityPanel }
