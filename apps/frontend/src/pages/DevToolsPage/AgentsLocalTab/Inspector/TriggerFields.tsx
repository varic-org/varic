// A trigger card's blanks for its kind: when a schedule runs, the Slack or Teams channel and words
// a chat kind listens for, a router's routes, a webhook's URL and prompt template.
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import { Box, Button, Checkbox, Flex, Input, MultiSelect, OptionSelect, Text, Textarea } from '@varic/ui'
import { X } from '@varic/ui/icons'
import type { AgentScope, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { TeamsConnection, TriggerConfig, TriggerKind } from '../../../../services/agentsTriggerTypes'
import { TriggerSlackUse } from '../../../../components/SlackConnect/TriggerSlackUse'
import { TriggerChatUse } from '../../../../components/ChatConnect/TriggerChatUse'
import { INTEGRATIONS_PATH, isTeamsChannel, triggerUse as teamsUse } from '../../../../components/TeamsConnect/model'
import { CopyButton } from '../CopyButton'
import { RouterFields } from '../RouterFields'
import { WebhookFields } from '../WebhookFields'
import type { CardKind, ScheduleWhen } from '../triggerConfig'
import { cronRuns, nextRuns } from '../triggerPresentation'
import { ChannelSelect, RefreshChannels, useTriggerSlack, useTriggerTeams } from '../triggerSlack'
import { GitHubFields } from './GitHubFields'
import { SMALL } from './parts'

export const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const OFTEN = [{ value: 'weekday', label: 'weekday' }, { value: 'day', label: 'day' }, ...DAYS.map((d, i) => ({ value: d, label: DAY_NAMES[i] })),
  { value: 'days', label: 'chosen days' }, { value: 'hour', label: 'hour' }, { value: 'interval', label: 'N minutes or hours' },
  { value: 'cron', label: 'cron schedule' }]
const OFTEN_SET: Record<string, TriggerConfig> = {
  weekday: { days: DAYS.slice(0, 5) }, day: { days: DAYS }, ...Object.fromEntries(DAYS.map(d => [d, { days: [d] }])),
  hour: { every: 60 }, interval: { every: 30 }, cron: { cron: '0 9 * * 1-5' },
}
const DAY_ITEMS = DAYS.map((d, i) => ({ value: d, label: DAY_NAMES[i].slice(0, 3) }))
export const FIELD = { size: 'sm', h: '28px', fontSize: '13px', bg: 'bg.canvas' } as const
const LINE = { align: 'center', wrap: 'wrap', gap: '6px', fontSize: '13.5px', color: 'fg.muted' } as const
const HINT: Partial<Record<TriggerKind, string>> = {
  mention: 'Anyone in the channel can start it. Each thread becomes its own chat.',
  match: 'Match: any word · Hears alerts other apps post there, too · At most one run per thread.',
  watch: 'Every new message goes to the agent, alerts from other apps too, all in one chat, so it remembers the earlier ones.{replies} With a decision model set, messages that plainly need nothing are skipped first, for a fraction of a cent.',
}

/** How often a saved schedule runs, as the card's "Every …" blank says it. */
export function oftenOf(c: TriggerConfig): string {
  if (c.cron) return 'cron'
  if (c.every) return c.every === 60 ? 'hour' : 'interval'
  const days = c.days ?? []
  if (days.join() === DAYS.slice(0, 5).join()) return 'weekday'
  if (days.length === 7) return 'day'
  return days.length === 1 ? days[0] : 'days'
}
const unitOf = (every?: number): 'min' | 'h' => every && every % 60 === 0 ? 'h' : 'min'
export const whenOf = (often: string): ScheduleWhen => often === 'cron' ? 'cron' : often === 'hour' || often === 'interval' ? 'repeat' : 'time'

interface ScheduleProps { config: TriggerConfig; set: (patch: Partial<TriggerConfig>) => void; often: string; onOften: (often: string) => void }

function ScheduleFields({ config, set, often, onOften }: ScheduleProps) {
  const [unit, setUnit] = useState(unitOf(config.every))
  const when = whenOf(often)
  const amount = config.every ? (unit === 'h' ? config.every / 60 : config.every) : ''
  const pick = (v: string) => { onOften(v); if (v === 'days') return; set(OFTEN_SET[v]); if (OFTEN_SET[v].every) setUnit(unitOf(OFTEN_SET[v].every)) }
  const runs = when === 'cron' ? cronRuns(config.cron ?? '').map(d => d.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })).join(' · ')
    : when === 'time' ? nextRuns(config.days ?? [], config.time || '09:00') : ''
  return <>
    <Flex {...LINE}>Every<Box w="170px"><OptionSelect size="sm" aria-label="How often" items={OFTEN} value={often} onValueChange={pick} /></Box>
      {often === 'days' && <Box w="100%"><MultiSelect size="sm" aria-label="Days" placeholder="Pick days" maxChips={4} minListWidth="160px"
        items={DAY_ITEMS} value={config.days ?? []} onValueChange={days => set({ days: DAYS.filter(d => days.includes(d)) })} /></Box>}
      {when === 'time' && <>at<Input {...FIELD} type="time" w="124px" aria-label="Time" value={config.time ?? ''} onChange={e => set({ time: e.target.value })} /></>}
      {often === 'interval' && <><Input {...FIELD} type="number" min={unit === 'h' ? 1 : 5} w="70px" aria-label="Interval" value={amount}
        onChange={e => set({ every: e.target.value ? Number(e.target.value) * (unit === 'h' ? 60 : 1) : undefined })} />
        <Box w="104px"><OptionSelect size="sm" aria-label="Interval unit" value={unit} items={[{ value: 'min', label: 'minutes' }, { value: 'h', label: 'hours' }]}
          onValueChange={v => { const u = v as 'min' | 'h'; set({ every: amount ? Number(amount) * (u === 'h' ? 60 : 1) : undefined }); setUnit(u) }} /></Box>apart</>}
      {when === 'cron' && <Input {...FIELD} w="150px" fontFamily="mono" aria-label="Cron schedule" placeholder="*/10 * * * *" value={config.cron ?? ''} onChange={e => set({ cron: e.target.value })} />}
      <Text fontSize="12px">{config.tz}</Text></Flex>
    <Text {...SMALL}>{when === 'repeat' ? `From when it is on, ${amount || 'N'} ${unit === 'h' ? 'hours' : 'minutes'} apart (5 minutes at the least).`
      : <>{when === 'cron' && <>Five fields — minute hour day month weekday. <code>0 9 * * 1-5</code> is 9:00 on weekdays. </>}Next runs: {runs || '—'}.</>}</Text>
    <Textarea aria-label="Prompt" rows={2} resize="vertical" fontSize="13px" bg="bg.canvas" placeholder="Daily check-in: list today’s todos, overdue first."
      value={config.prompt ?? ''} onChange={e => set({ prompt: e.target.value })} />
    <Checkbox checked={!!config.continue} onChange={on => set({ continue: on })}>
      <Text fontSize="12.5px" color="fg.muted">Continue the same chat each time — each run sees what the last one did</Text></Checkbox>
  </>
}

function Words({ words, onChange }: { words: string[]; onChange: (words: string[]) => void }) {
  const [word, setWord] = useState('')
  const add = () => { if (word.trim()) onChange([...words, word.trim()]); setWord('') }
  return <>{words.map((w, i) => <Flex key={`${w}-${i}`} as="span" align="center" gap="2px" h="24px" pl="9px" pr="3px"
    borderRadius="full" bg="accent.subtle" color="fg.default" fontSize="12.5px" fontWeight={600}>{w}
    <Button variant="ghost" size="sm" h="18px" minW="18px" p="0" aria-label={`Remove ${w}`} onClick={() => onChange(words.filter((_, j) => j !== i))}><X size={10} /></Button></Flex>)}
    <Input {...FIELD} w="110px" aria-label="Add a word" placeholder="add a word" value={word} onChange={e => setWord(e.target.value)}
      onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); add() } }} onBlur={add} /></>
}

interface TriggerFieldsProps extends ScheduleProps {
  kind: CardKind
  /** Where the chosen agent runs: whose GitHub lists the repos. */
  scope: AgentScope | null
  agents: LocalAgent[]
  slack: ReturnType<typeof useTriggerSlack>
  /** Teams: its teams' channels are offered beside Slack's. */
  teams?: ReturnType<typeof useTriggerTeams>
  bot: string
  cloud: boolean
  webhook: { url: string; sample: string; onSample: (s: string) => void; onNewUrl?: () => void }
  onConnections?: () => void
}

export function TriggerFields({ kind, scope, config, set, often, onOften, agents, slack, teams, bot, cloud, webhook, onConnections }: TriggerFieldsProps) {
  const navigate = useNavigate()
  const viaTeams = !!teams?.ready
  const tc = teams?.connection ?? null
  const channel = <Box minW="170px" flex="1"><ChannelSelect connection={slack.connection} ready={slack.ready} teams={viaTeams ? tc : null} teamsCan={!!tc?.available} bot={bot} id={config.channel_id}
    name={config.channel_name} onChange={(channel_id, channel_name) => set({ channel_id, channel_name })} /></Box>
  const words = <Words words={config.words ?? []} onChange={w => set({ words: w })} />
  const check = (key: 'skip_others' | 'only_words' | 'own_chats' | 'quiet', label: ReactNode) => <Checkbox checked={!!config[key]} onChange={on => set({ [key]: on })}>
    <Text fontSize="12.5px" color="fg.muted">{label}</Text></Checkbox>
  const team = slack.connection?.team ? ` · ${slack.connection.team}` : ''
  if (kind === 'schedule') return <ScheduleFields config={config} set={set} often={often} onOften={onOften} />
  if (kind === 'github') return <GitHubFields scope={scope} config={config} set={set} cloud={cloud} />
  if (kind === 'webhook') return <WebhookFields prompt={config.prompt ?? ''} onPrompt={prompt => set({ prompt })} sample={webhook.sample}
    onSample={webhook.onSample} url={webhook.url} onNewUrl={webhook.onNewUrl} cloud={cloud} />
  const apps = viaTeams ? (slack.ready ? 'Slack or Teams' : 'Teams') : `Slack${team}`
  const neither = !slack.connection?.connected && !tc?.connected
  const teamsCan = !!tc?.available  // a personal workspace can't have Teams; unknown yet: say Slack
  const teamsBroken = !!tc?.connected && !tc.listening && !tc.waiting
  const refresh = async () => { await Promise.all([slack.ready && slack.refresh(), viaTeams && teams!.reload()]) }
  return <>
    <Flex {...LINE}>
      {kind === 'mention' && <>Someone writes @{bot} in {apps}{channel}</>}
      {kind === 'watch' && <>Any new message in {apps}{channel}</>}
      {kind === 'match' && <>A message in {apps}{channel}contains{words}</>}
      {kind === 'router' && <>@{bot} in {apps}{channel}picks the right agent</>}
    </Flex>
    {slack.ready && teamsBroken && <Text {...SMALL} color="warning.solid">Teams isn’t listening — its channels are hidden.{' '}
      <Button variant="link" size="sm" onClick={() => navigate(INTEGRATIONS_PATH)}>Fix in Integrations</Button></Text>}
    {viaTeams && !slack.ready && !tc!.teams.length && <Text {...SMALL}>Varic is in no team yet. Add it to a team in Teams, then refresh.</Text>}
    {kind === 'watch' && <><Textarea aria-label="What to watch for" rows={2} resize="vertical" fontSize="13px" bg="bg.canvas"
      placeholder="Errors in checkout and failed deploys: say what broke." value={config.prompt ?? ''} onChange={e => set({ prompt: e.target.value })} />
      {check('only_words', 'Only send messages with these words — off: every message goes to the agent, and it decides')}
      {check('own_chats', 'A new chat for each message, answered in its thread — for support requests. Off: one chat for the whole channel')}
      {config.only_words && <Flex align="center" wrap="wrap" gap="6px">{words}</Flex>}</>}
    {kind === 'router' && <RouterFields config={config} agents={agents} onChange={set} />}
    {(kind === 'match' || kind === 'watch') && check('quiet', `Work quietly — post nothing in the thread. Mention @${bot} there to talk to it`)}
    {check('skip_others', 'Skip thread replies addressed to someone else — off: the agent reads them and stays quiet unless asked')}
    {HINT[kind] && !(kind === 'watch' && config.own_chats) && <Text {...SMALL}>{HINT[kind]?.replace('{replies}', config.quiet ? '' : ' It replies in a thread only when a message needs attention.')}</Text>}
    {chatUse({ config, slack, teams: tc, cloud })}
    <Flex align="center" gap="6px" wrap="wrap" {...SMALL}>
      {slack.ready && <><Text>Not listed? Invite @{slack.connection?.bot_user || bot} to the channel, then refresh.</Text><CopyButton text={`/invite @${slack.connection?.bot_user || bot}`} label="Copy /invite" /></>}
      {viaTeams && <Text>Not listed? Add Varic to that team in Teams, then refresh.</Text>}
      {slack.ready || viaTeams
        ? <RefreshChannels slack={{ refreshing: slack.refreshing || !!teams?.refreshing, refresh }} />
        : neither
          ? <><Text>{teamsCan ? 'Connect Slack or Teams to pick a channel.' : 'Connect Slack to pick a channel.'}</Text>
            {onConnections && <Button size="sm" variant="outline" onClick={onConnections}>Connect Slack</Button>}
            {teamsCan && <Button size="sm" variant="outline" onClick={() => navigate(INTEGRATIONS_PATH)}>Connect Teams</Button>}</>
          : onConnections && <Button size="sm" variant="outline" onClick={onConnections}>Set up Slack</Button>}
      <Button size="sm" variant="ghost" disabled title="Coming soon">Add a source</Button>
    </Flex>
  </>
}

/** Which connection the trigger uses: its channel's app; for any channel, the app it is limited to, else every app that is there. */
function chatUse({ config, slack, teams, cloud }: { config: TriggerConfig; slack: ReturnType<typeof useTriggerSlack>; teams: TeamsConnection | null; cloud: boolean }) {
  const slackOn = !!slack.connection?.connected, teamsOn = !!teams?.connected
  const anywhere = config.channel_id === '*'
  const teamsPath = isTeamsChannel(config.channel_id) || (anywhere && (config.app === 'teams' || (!config.app && teamsOn && !slackOn)))
  if (teamsPath) return <TriggerChatUse use={teamsUse(teams)} mark="teams" path={INTEGRATIONS_PATH} />
  if (anywhere && !config.app && teamsOn && slackOn && slack.ready && teams!.listening) return <TriggerChatUse mark="slack" path={INTEGRATIONS_PATH}
    use={{ tone: 'ok', title: 'Uses Slack and Teams · Team connections (always on)', sub: [slack.connection?.team, teams!.teams.map(t => t.name).join(', ')].filter(Boolean).join(' · ') }} />
  return <TriggerSlackUse kind={cloud ? 'cloud' : 'computer'} status={slack.connection} />
}
