// My model's whole pane for one holder -- a project's own server, or a workspace's -- as the
// model picker's "Test your server" dialog shows it: the facts, the model list with Test per
// model, and the connect form when none is connected. Settings › AI providers draws the same
// parts (`ConnectedServer`, `ConnectForm`) inside each provider card instead.
//
// THE ONE FACT THREADED IN is `projectIsLocal`, and it decides the TITLE AND THE COPY only: where
// the server may be differs per prober (this computer dials a private address; varic.ai refuses
// one), so the form is handed the finished sentence, never the fact.

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Badge, Box, Button, Flex, Heading, Skeleton, Text } from '@varic/ui'
import { endpointService } from '../../../services/endpointService'
import type { EndpointScope } from '../../../services/endpointService'
import type { EndpointStatus } from '../../../services/endpointTypes'
import type { EndpointView } from './endpointState'
import { keyHome, statusToView } from './endpointState'
import { ConnectForm } from './ConnectForm'
import { ConnectedServer } from './ConnectedServer'
import { AddFoot, FactsBox, FactsLine, Group, ListCard } from './serverParts'
import { SERVER_PLACEHOLDER } from './placeholders'

/** A project's own server, or -- `projectId` null -- the workspace's: what every project with
 *  none of its own, and work with no project, dials. */
type ServerPaneWhere = { projectId: number; workspaceId?: never } | { projectId: null; workspaceId: number }

interface ServerPaneProps {
  /** THE TITLE AND THE COPY, and nothing else: where the SERVER would be, which follows the
   *  project rather than the host — a local project read in an ordinary browser keeps "on
   *  this Mac", because the server really would be on it, and the same is true of the address
   *  it is told to use. Derived from `execution_mode`, which has an unresolved state: being
   *  wrong for 200ms costs a re-rendered sentence. */
  projectIsLocal: boolean
}

// TWO SENTENCES, AND NO PROGRAM NAMES. Three wordings have been rejected here, each for the
// same reason: the reader hits a clause they can neither check nor act on. First it was the
// protocol ("anything that speaks the Anthropic Messages API" — read on the shipped screen,
// it meant nothing). Then it was a list of five programs, which reads as five
// integrations and is a decision nobody asked to be handed on arrival: varic has written no
// integration, it accepts an address.
//
// What a reader needs on arrival is what this screen is FOR and what it costs them in trust.
// Which program to install is a question they only have once they have decided to, and the
// refusal sentences answer it precisely when it is live — a server that does not work is
// told so by name, with the remedy (see ConnectForm's KEY_NOTE and serverprobe.py's
// NOT_THE_MESSAGES_API). Teaching in the empty state is the same mistake one page smaller.
const INTRO =
  'Use a model server you run yourself. Your code and prompts go to it and nowhere ' +
  'else — varic hosts nothing.'

// At the workspace: who dials it. A project's own server, set in its Settings, still wins there.
const WORKSPACE_NOTE = 'Every project and agent in this workspace can use it, unless a project connects its own.'

// WHERE THE SERVER MAY BE, which is a different answer per plane and not a matter of taste:
// the local prober dials from this Mac and accepts a private address, and varic.ai's refuses
// one. Said as a fact about the reader's own network rather than as a rule, and the second
// sentence is the reason — a constraint with no cause reads as varic being difficult.
const EMPTY_STATE_LOCAL = 'A server you run — on this computer, or anywhere on your network.'
const EMPTY_STATE_CLOUD =
  'A server you run, reachable from the internet at an https address — the Varic server is ' +
  'what dials it, so an address only your network can see will not work.'

// The address field's example, same split and the same reason. An internal hostname here is
// the one instruction on this screen that varic.ai answers with UNRESOLVABLE.
const URL_PLACEHOLDER_LOCAL = SERVER_PLACEHOLDER.local
const URL_PLACEHOLDER_CLOUD = SERVER_PLACEHOLDER.cloud

/** The header's right half. Its bold word is the STATE — what the reader came to check. */
function headState(view: EndpointView): { prefix: string; state: string } | null {
  switch (view.kind) {
    case 'loading': return null
    case 'load_error': return { prefix: '', state: 'couldn’t check' }
    case 'disconnected': return { prefix: '', state: 'no server connected' }
    case 'connected': return { prefix: view.host.trim() ? `${view.host} · ` : '', state: 'connected' }
  }
}

// The mock's `.pagehead`: baseline-aligned, a serif 20px title and a 12px muted sub, over a
// hairline. A capability header like the other tabs — deliberately NOT a Settings pane title.
function PageHead({ title, view }: { title: string; view: EndpointView }) {
  const sub = headState(view)
  return (
    <Flex
      align="baseline"
      gap="12px"
      pb="12px"
      mb="18px"
      borderBottom="1px solid"
      borderColor="border.default"
    >
      <Heading level={2} fontSize="20px" lineHeight="1.25">{title}</Heading>
      {sub && (
        <Text fontSize="12px" color="fg.muted">
          {sub.prefix}
          <Text as="span" fontWeight={600} color="fg.default">{sub.state}</Text>
        </Text>
      )}
    </Flex>
  )
}

export default function ServerPane({ projectId, workspaceId, projectIsLocal }: ServerPaneProps & ServerPaneWhere) {
  const scope = useMemo<EndpointScope>(() => projectId !== null ? projectId : { workspaceId }, [projectId, workspaceId])
  // A workspace's pane is local exactly when it is the desktop app's own: its key is just me.
  const keyNote = keyHome(scope, projectIsLocal)
  const workspace = projectId === null
  const [view, setView] = useState<EndpointView>({ kind: 'loading' })
  const [formOpen, setFormOpen] = useState(false)
  // The per-model Test server results the connection keeps (D2) — beside the view, which
  // `endpointState` owns and tests.
  const [checks, setChecks] = useState<EndpointStatus['checks']>({})

  const load = useCallback(() => {
    setView({ kind: 'loading' })
    endpointService.get(scope)
      .then(status => { setView(statusToView(status)); setChecks(status.checks) })
      .catch(() => setView(statusToView(null)))
  }, [scope])

  useEffect(() => { load() }, [load])

  const adopt = (status: EndpointStatus) => {
    setFormOpen(false)
    setView(statusToView(status))
    setChecks(status.checks)
  }

  return (
    <Box flex="1" overflowY="auto" px="28px" py="20px">
      <Box maxW="760px">
        <PageHead
          title={workspace ? 'My model' : projectIsLocal ? 'My model on this computer' : 'My model for this project'}
          view={view}
        />

        <Text textStyle="bodySmall" color="fg.muted" mb="16px" lineHeight="1.5">
          {INTRO}{workspace ? ` ${WORKSPACE_NOTE}` : ''}
        </Text>

        {view.kind === 'loading' && (
          <Box>
            <Skeleton h="58px" borderRadius="8px" mb="20px" />
            <Skeleton h="80px" borderRadius="8px" />
          </Box>
        )}

        {view.kind === 'load_error' && (
          <Box>
            <Text textStyle="bodySmall" color="danger.solid" lineHeight="1.6" mb="12px">
              Couldn’t check whether this {workspace ? 'workspace' : 'project'} has a server connected.
            </Text>
            <Button variant="outline" onClick={load}>Try again</Button>
          </Box>
        )}

        {view.kind === 'disconnected' && (
          <Box>
            <FactsBox badge={<Badge tone="neutral" variant="subtle" size="sm" shape="pill">Not connected</Badge>}>
              <FactsLine>{projectIsLocal ? EMPTY_STATE_LOCAL : EMPTY_STATE_CLOUD}</FactsLine>
            </FactsBox>
            <Group label="My model">
              <ListCard>
                {formOpen
                  ? (
                    <ConnectForm
                      scope={scope}
                      urlPlaceholder={projectIsLocal ? URL_PLACEHOLDER_LOCAL : URL_PLACEHOLDER_CLOUD}
                      keyNote={keyNote}
                      onConnected={adopt}
                      onCancel={() => setFormOpen(false)}
                    />
                  )
                  : (
                    <AddFoot bordered={false} onClick={() => setFormOpen(true)}>
                      ＋ Connect a server
                    </AddFoot>
                  )}
              </ListCard>
            </Group>
          </Box>
        )}

        {view.kind === 'connected' && (
          <ConnectedServer view={view} checks={checks} scope={scope} keyNote={keyNote} onChanged={adopt} />
        )}
      </Box>
    </Box>
  )
}
