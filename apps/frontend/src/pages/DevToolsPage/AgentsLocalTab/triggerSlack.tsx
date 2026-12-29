// The chat apps a trigger listens through (Slack and Teams), and its channel blank:
// one for the Triggers page's form and the inspector's card.
import { useCallback, useEffect, useState } from 'react'
import { Button, SearchSelect } from '@varic/ui'
import { RefreshCw } from '@varic/ui/icons'
import type { SlackConnection, TeamsConnection } from '../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import { extractError } from '../../../utils/apiError'
import { isTeamsChannel, teamsChannels } from '../../../components/TeamsConnect/model'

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

/** The workspace's Teams and each team's channels: ready once Teams really reaches this server. */
export function useTriggerTeams(project: number | null, workspace: number | null) {
  const [connection, setConnection] = useState<TeamsConnection | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const load = useCallback(async () => {
    if (!project && !workspace) return
    try { setConnection(await service.teams(project ? { project_id: project } : { workspace_id: workspace! }, { channels: true })) } catch { setConnection(null) }
  }, [project, workspace])
  useEffect(() => { setConnection(null); void load() }, [load])
  const reload = async () => {
    setRefreshing(true)
    try { await load() } finally { setRefreshing(false) }
  }
  return { connection, reload, refreshing, ready: !!connection?.connected && connection.listening }
}

/** Asks Slack again for the channels the bot is in; held while it asks. */
export function RefreshChannels({ slack }: { slack: Pick<ReturnType<typeof useTriggerSlack>, 'refresh' | 'refreshing'> }) {
  return <Button size="sm" variant="ghost" loading={slack.refreshing} loadingText="Refreshing…" disabled={slack.refreshing} onClick={() => void slack.refresh()}>
    <RefreshCw size={12} />Refresh</Button>
}

interface ChannelSelectProps {
  connection: SlackConnection | null
  ready: boolean
  /** Listening Teams, whose teams' channels are offered too, as "Team › Channel". */
  teams?: TeamsConnection | null
  bot: string
  id?: string
  name?: string
  /** This workspace can have Teams (a personal one cannot). */
  teamsCan?: boolean
  disabled?: boolean
  /** Offer "Anywhere" too (a trigger's choice). */
  anywhere?: boolean
  /** Channels already chosen, left out. */
  skip?: string[]
  onChange: (id: string, name: string) => void
}

/** Anywhere the bot is, or one channel it is in; a saved channel it has left stays choosable. With
 *  Teams too, channels group by app: Slack, then each team. */
export function ChannelSelect({ connection, ready, teams, teamsCan = true, bot, id, name, disabled, anywhere = true, skip = [], onChange }: ChannelSelectProps) {
  const channels = ready ? connection?.channels ?? [] : []
  const joined = teams?.listening ? teamsChannels(teams) : []
  const slackGroup = joined.length ? 'Slack' : `@${bot} is in`
  const items = [...channels.map(c => ({ value: c.id, label: `#${c.name}`, group: slackGroup, name: c.name })),
    ...joined.map(c => ({ value: c.id, label: c.label, group: `Teams · ${c.team}`, name: c.label }))].filter(c => !skip.includes(c.value))
  const kept = id && id !== '*' && !items.some(c => c.value === id)
  const keptItem = kept ? [{ value: id, label: isTeamsChannel(id) ? name || id : `#${name || id}`, group: isTeamsChannel(id) ? 'Teams' : slackGroup, name: name ?? '' }] : []
  const any = { value: '*', label: `Anywhere @${bot} is` }
  const on = ready || joined.length > 0
  return <SearchSelect size="sm" aria-label="Channel" placeholder={on ? 'Find a channel' : teamsCan ? 'Connect Slack or Teams first' : 'Connect Slack first'}
    disabled={!on || disabled} value={id || ''} emptyText={joined.length ? 'No channels match.' : 'No joined channels match.'}
    items={[...(anywhere ? [any] : []), ...[...keptItem, ...items].map(({ value, label, group }) => ({ value, label, group }))]}
    onValueChange={v => onChange(v, v === '*' ? '' : items.find(c => c.value === v)?.name ?? name ?? '')} />
}
