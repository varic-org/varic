// The trigger form's line for a Slack trigger: which Slack connection it uses.
import type { SlackConnection, SlackKind } from '../../services/agentsTriggerTypes'
import { TriggerChatUse } from '../ChatConnect/TriggerChatUse'
import { integrationsPath, triggerUse } from './model'

export function TriggerSlackUse({ kind, status }: { kind: SlackKind; status: SlackConnection | null }) {
  return <TriggerChatUse use={triggerUse(kind, status)} mark="slack" path={integrationsPath(kind)} />
}
