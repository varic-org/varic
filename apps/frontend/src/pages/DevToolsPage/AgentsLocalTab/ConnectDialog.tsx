// A need's Connect, opened over the page that asked: the same Integrations, Slack setup or This
// computer's GitHub the app shows elsewhere, in a dialog, so connecting never leaves an agent's setup.
// Every connection an agent uses is kept by the backend it runs on, which is this page's own: in the
// desktop app that is this computer, never the Varic server's Integrations.
import { useMemo } from 'react'
import { Box, Button, Modal, ModalBody, ModalFooter, ModalHeader, ModalTitle } from '@varic/ui'
import { SlackDialog } from '../../../components/SlackConnect/SlackDialog'
import { useSlackKinds } from '../../../components/SlackConnect/useSlack'
import type { SlackScope } from '../../../services/agentsTriggerService'
import type { SlackKind } from '../../../services/agentsTriggerTypes'
import IntegrationsTab from '../IntegrationsTab'
import { MyGitHub } from '../WorkspaceSettings/MyGitHub'

/** Integrations at `section`, a project's (`projectId`) or the workspace's; with `slack`, that Slack
 *  setup alone; with `mine`, that workspace's GitHub on this computer; or, with `tracker`, the
 *  issue trackers, at the one those words name. */
export interface Place { title: string; section?: string; projectId: number | null; slack?: SlackKind; mine?: number; tracker?: string }

interface ConnectDialogProps {
  place: Place | null
  /** Its agents run on this computer. */
  here: boolean
  /** Closed, connected or not. */
  onClose: () => void
}

const ACTIVE_WORKSPACE: SlackScope = {}

/** Only the kind this page manages: the other one's door leaves the page. */
function SlackPlace({ projectId, start, onClose }: { projectId: number | null; start: SlackKind; onClose: () => void }) {
  const scope = useMemo(() => projectId === null ? ACTIVE_WORKSPACE : { project_id: projectId }, [projectId])
  const k = useSlackKinds(scope)
  return <SlackDialog open onClose={onClose} scope={scope} shown={k.shown.filter(x => x.manage)} note="" status={k.status} other={k.other}
    onChanged={s => { k.setStatus(s); void k.load() }} start={start} />
}

export function ConnectDialog({ place, here, onClose }: ConnectDialogProps) {
  if (place?.slack) return <SlackPlace projectId={place.projectId} start={place.slack} onClose={onClose} />
  return <Modal open={!!place} onOpenChange={o => { if (!o) onClose() }} size="4xl">
    {place && <>
      <ModalHeader><ModalTitle>{place.title}</ModalTitle></ModalHeader>
      <ModalBody>
        <Box maxH="70vh" minH="240px" overflowY="auto">
          {place.mine !== undefined ? <MyGitHub workspaceId={place.mine} />
            : <IntegrationsTab projectId={place.projectId} isLocal={here && !!window.varic} initialSection={place.section} tracker={place.tracker} scopeName={here ? 'this computer' : undefined} />}
        </Box>
      </ModalBody>
      <ModalFooter><Button onClick={onClose}>Done</Button></ModalFooter>
    </>}
  </Modal>
}
