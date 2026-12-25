// Slack's own small pieces: its badge, its manifest, its refusals and Add to Slack. The pieces
// every chat app shares are `ChatConnect/parts`.
import { StatusBadge } from '@varic/ui'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { SlackScope } from '../../services/agentsTriggerService'
import { connectionService } from '../../services/connectionService'
import type { ConnectionScope } from '../../services/connectionService'
import type { SlackConnection, SlackRefusal } from '../../services/agentsTriggerTypes'
import { refusalOf as chatRefusal } from '../ChatConnect/parts'
import { badge } from './model'

export function SlackBadge({ status }: { status: SlackConnection | null }) {
  const b = badge(status)
  return <StatusBadge label={b.label} tone={b.tone} />
}

export async function manifestText(): Promise<string> {
  return JSON.stringify(await service.manifest(), null, 2)
}

export const connectionScope = (s: SlackScope): ConnectionScope =>
  'project_id' in s ? s.project_id : { workspaceId: s.workspace_id }

export const refusalOf = (e: unknown) => chatRefusal<SlackRefusal>(e)

/** "Add to Slack": the consent page opens in the system browser on the desktop. */
export async function startOAuth(scope: SlackScope): Promise<string> {
  try {
    const url = await connectionService.slackOAuthStart(connectionScope(scope))
    if (window.varic?.openExternal) window.varic.openExternal(url)
    else window.location.href = url
    return ''
  } catch (e) {
    const r = (e as { response?: { status?: number; data?: { detail?: unknown } } }).response
    const detail = r?.data?.detail
    return r?.status === 503 ? 'Add to Slack isn’t set up on this server — use your own Slack app.'
      : r?.status === 404 ? 'This isn’t available to you any more — reload the page and try again.'
        : r?.status === 409 && typeof detail === 'string' && detail.trim() ? detail
          : 'Couldn’t start Add to Slack. Please try again.'
  }
}
