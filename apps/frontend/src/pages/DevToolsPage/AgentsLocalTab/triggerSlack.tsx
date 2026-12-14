// The Slack a trigger listens through, and its channel blank: one for the Triggers page's form and
// the inspector's card.
import { useCallback, useEffect, useState } from 'react'
import { SearchSelect } from '@varic/ui'
import type { SlackConnection } from '../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import { extractError } from '../../../utils/apiError'

/** Whose Slack: the agent's project's (its own, else its workspace's), else its workspace's. */
export function useTriggerSlack(project: number | null, workspace: number | null) {
  const [connection, setConnection] = useState<SlackConnection | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(async (fresh = false) => {
    if (!project && !workspace) return
    try { setConnection(await service.slack(project ? { project_id: project } : { workspace_id: workspace! }, { channels: true, fresh })); setError('') }
    catch (e) { setError(extractError(e, 'Could not check Slack.')) }
  }, [project, workspace])
  useEffect(() => { setConnection(null); void load() }, [load])
  // Ready means Slack's events reach this backend now, not merely that a row exists.
  return { connection, error, reload: load, ready: !!connection?.connected && connection.listening }
}

interface ChannelSelectProps {
  connection: SlackConnection | null
  ready: boolean
  bot: string
  id?: string
  name?: string
  onChange: (id: string, name: string) => void
}

/** Any channel the bot is in, or one of them; a saved channel it has left stays choosable. */
export function ChannelSelect({ connection, ready, bot, id, name, onChange }: ChannelSelectProps) {
  const channels = connection?.channels ?? []
  const kept = id && id !== '*' && !channels.some(c => c.id === id)
  return <SearchSelect size="sm" aria-label="Channel" placeholder={ready ? 'Find a channel' : 'Connect Slack first'}
    disabled={!ready} value={id || ''} emptyText="No joined channels match."
    items={[{ value: '*', label: `Any channel @${bot} is in` },
      ...(kept ? [{ value: id, label: `#${name || id}`, group: `@${bot} is in` }] : []),
      ...channels.map(c => ({ value: c.id, label: `#${c.name}`, group: `@${bot} is in` }))]}
    onValueChange={v => onChange(v, v === '*' ? '' : channels.find(c => c.id === v)?.name ?? name ?? '')} />
}
