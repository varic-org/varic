// The Slack channel a trigger listens in, picked in the chat: for a channel question, and on the
// setup card for each Slack trigger that has none.
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import type { AgentScope } from '../../../../services/agentsLocalTypes'
import type { Runs } from '../agentScope'
import { useNeedFix } from '../TemplateGallery/Needs'
import { ChannelSelect, RefreshChannels, useTriggerSlack } from '../triggerSlack'

export interface ChannelRow { key: string; label?: string; id?: string; name?: string }

interface ChannelPickProps {
  rows: ChannelRow[]
  scope: AgentScope
  runs: Runs
  disabled?: boolean
  onPick: (key: string, channel: { id: string; name: string }) => void
  /** The connect dialog closed, connected or not. */
  onConnected: () => void
}

export function ChannelPick({ rows, scope, runs, disabled, onPick, onConnected }: ChannelPickProps) {
  const slack = useTriggerSlack('project_id' in scope ? scope.project_id : null, 'workspace_id' in scope ? scope.workspace_id : null)
  const again = () => { void slack.refresh(); onConnected() }
  const { run, dialog } = useNeedFix({ scope, runs, onRecheck: again, onConnected: again })
  const { connection } = slack
  const bot = connection?.bot_user || pageHandle()
  const refresh = <RefreshChannels slack={slack} />
  const line = (say: ReactNode, action: ReactNode) => <Flex align="center" gap="6px" wrap="wrap" fontSize="12.5px" color="fg.muted">
    <Text flex="1" minW="180px">{say}</Text>{action}</Flex>
  const body = slack.error ? line(slack.error, refresh)
    : !connection ? <Text fontSize="12.5px" color="fg.muted">Loading channels…</Text>
      : !connection.connected ? line('Connect Slack to pick a channel.', <Button size="sm" variant="outline" onClick={() => run.slack()}>Connect Slack</Button>)
        : !slack.ready ? line(`Slack is not listening: ${connection.reason}`, <>{refresh}<Button size="sm" variant="outline" onClick={() => run.slack()}>Open Slack</Button></>)
          : !connection.channels.length ? line(<>@{bot} is in no channel yet. Send <code>/invite @{bot}</code> in one, then refresh.</>, refresh)
            : <>
              {rows.map(r => <Box key={r.key}>
                {r.label && <Text mb="4px" fontSize="12.5px" fontWeight={500}>{r.label}</Text>}
                <ChannelSelect connection={connection} ready bot={bot} id={r.id} name={r.name} disabled={disabled} onChange={(id, name) => onPick(r.key, { id, name })} />
              </Box>)}
              {line(<>Not listed? Send <code>/invite @{bot}</code> in it, then refresh.</>, refresh)}
            </>
  return <Flex direction="column" gap="8px">{body}{dialog}</Flex>
}
