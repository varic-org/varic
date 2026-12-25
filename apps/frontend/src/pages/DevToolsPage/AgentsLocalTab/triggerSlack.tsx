// The chat apps a trigger listens through (Slack, and Teams for mentions), and its channel blank:
// one for the Triggers page's form and the inspector's card.
import { useCallback, useEffect, useState } from 'react'
import { Button, SearchSelect } from '@varic/ui'
import { RefreshCw } from '@varic/ui/icons'
import type { SlackConnection, TeamsConnection } from '../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import { extractError } from '../../../utils/apiError'

/** Whose Slack: the agent's project's (its own, else its workspace's), else its workspace's. */
export function useTriggerSlack(project: number | null, workspace: number | null) {
  const [connection, setConnection] = useState<SlackConnection | null>(null)
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const load = useCallback(async (fresh = false) => {
    if (!project && !workspace) return
    try { setConnection(await service.slack(project ? { project_id: project } : { workspace_id: workspace! }, { channels: true, fresh })); setError('') }
    catch (e) { setError(extractError(e, 'Could not check Slack.')) }
  }, [project, workspace])
  useEffect(() => { setConnection(null); void load() }, [load])
  const refresh = async () => {
    setRefreshing(true)
    try { await load(true) } finally { setRefreshing(false) }
  }
  // Ready means Slack's events reach this backend now, not merely that a row exists.
  return { connection, error, reload: load, refresh, refreshing, ready: !!connection?.connected && connection.listening }
}

/** The workspace's Teams, for a mention trigger: ready once Teams really reaches this server. */
export function useTriggerTeams(project: number | null, workspace: number | null) {
  const [connection, setConnection] = useState<TeamsConnection | null>(null)
  const load = useCallback(async () => {
    if (!project && !workspace) return
    try { setConnection(await service.teams(project ? { project_id: project } : { workspace_id: workspace! })) } catch { setConnection(null) }
  }, [project, workspace])
  useEffect(() => { setConnection(null); void load() }, [load])
  return { connection, reload: load, ready: !!connection?.connected && connection.listening }
}

/** Asks Slack again for the channels the bot is in; held while it asks. */
export function RefreshChannels({ slack }: { slack: Pick<ReturnType<typeof useTriggerSlack>, 'refresh' | 'refreshing'> }) {
  return <Button size="sm" variant="ghost" loading={slack.refreshing} loadingText="Refreshing…" disabled={slack.refreshing} onClick={() => void slack.refresh()}>
    <RefreshCw size={12} />Refresh</Button>
}

interface ChannelSelectProps {
  connection: SlackConnection | null
  ready: boolean
  /** Listening Teams whose teams are offered too (mention triggers); a team's id is its General channel's. */
  teams?: TeamsConnection | null
  bot: string
  id?: string
  name?: string
  disabled?: boolean
  onChange: (id: string, name: string) => void
}

/** Anywhere the bot is, or one channel it is in; a saved channel it has left stays choosable. With
 *  Teams too, channels group by app: Slack, then each team. */
export function ChannelSelect({ connection, ready, teams, bot, id, name, disabled, onChange }: ChannelSelectProps) {
  const channels = ready ? connection?.channels ?? [] : []
  const joined = teams?.listening ? teams.teams : []
  const slackGroup = joined.length ? 'Slack' : `@${bot} is in`
  const items = [...channels.map(c => ({ value: c.id, label: `#${c.name}`, group: slackGroup, name: c.name })),
    ...joined.map(t => ({ value: t.id, label: 'General', group: `Teams · ${t.name}`, name: `${t.name} › General` }))]
  const kept = id && id !== '*' && !items.some(c => c.value === id)
  const keptItem = kept ? [{ value: id, label: id.startsWith('19:') ? name || id : `#${name || id}`, group: id.startsWith('19:') ? 'Teams' : slackGroup, name: name ?? '' }] : []
  const any = { value: '*', label: `Anywhere @${bot} is` }
  const on = ready || joined.length > 0
  return <SearchSelect size="sm" aria-label="Channel" placeholder={on ? 'Find a channel' : 'Connect Slack first'}
    disabled={!on || disabled} value={id || ''} emptyText={joined.length ? 'No channels match.' : 'No joined channels match.'}
    items={[any, ...[...keptItem, ...items].map(({ value, label, group }) => ({ value, label, group }))]}
    onValueChange={v => onChange(v, v === '*' ? '' : items.find(c => c.value === v)?.name ?? name ?? '')} />
}
