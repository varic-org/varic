import type { AgentTrigger, TriggerConfig, TriggerFire } from '../../../services/agentsTriggerTypes'

export function latestFailures(fires: TriggerFire[]): Set<number> {
  const latest = new Map<number, TriggerFire>()
  for (const fire of fires) {
    if (fire.trigger_id === null) continue
    const previous = latest.get(fire.trigger_id)
    if (!previous || Date.parse(fire.started_at) > Date.parse(previous.started_at) ||
      (fire.started_at === previous.started_at && fire.turn_id > previous.turn_id)) latest.set(fire.trigger_id, fire)
  }
  return new Set([...latest].filter(([, f]) => f.status === 'failed').map(([id]) => id))
}

const WEEK = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
export function scheduleDays(days: string[]): string {
  const set = new Set(days)
  if (!days.length || set.size === 7) return 'Every day'
  if (set.size === 5 && WEEK.slice(0, 5).every(d => set.has(d))) return 'Weekdays'
  return WEEK.filter(d => set.has(d)).map(d => d[0].toUpperCase() + d.slice(1)).join(', ')
}

export function everyPhrase(days: string[], time?: string) {
  const label = scheduleDays(days)
  const when = label === 'Every day' ? 'day' : label === 'Weekdays' ? 'weekday' : label
  return time ? `${when} at ${time}` : when
}

/** When a cron runs, in words; the cron itself when there is no short way to say it. */
function cronLabel(cron: string): string {
  const expr = cron.trim().split(/\s+/).join(' ')
  const at = expr.match(/^([0-5]?\d) ([01]?\d|2[0-3]) \* \* (\*|[0-7](?:[-,][0-7])*)$/)
  if (at) {
    const days = at[3] === '*' ? [] : cronField(at[3], 0, 7)?.map(d => WEEK[(d + 6) % 7])
    if (days) return `Every ${everyPhrase(days, `${at[2].padStart(2, '0')}:${at[1].padStart(2, '0')}`)}`
  }
  // A step that does not divide the hour or the day starts over there, so "every" would be wrong.
  const minutes = expr.match(/^\*\/([1-9]\d?) \* \* \* \*$/), hours = expr.match(/^[0-5]?\d \*\/([1-9]\d?) \* \* \*$/)
  if (minutes && 60 % Number(minutes[1]) === 0) return `Every ${minutes[1]} min`
  if (hours && 24 % Number(hours[1]) === 0) return `Every ${hours[1]} h`
  return /^[0-5]?\d \* \* \* \*$/.test(expr) ? 'Every hour' : `Cron ${cron}`
}

export function scheduleLabel(c: { at?: string; every?: number; cron?: string; days?: string[]; time?: string }): string {
  if (c.at) return `Once at ${new Date(c.at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`
  if (c.every) return c.every % 60 === 0 ? `Every ${c.every / 60} h` : `Every ${c.every} min`
  if (c.cron) return cronLabel(c.cron)
  return `Every ${everyPhrase(c.days ?? [], c.time || '09:00')}`
}

const CRON_RANGES = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]]
function cronField(text: string, lo: number, hi: number): number[] | null {
  const out = new Set<number>()
  for (const part of text.split(',')) {
    const m = part.match(/^(?:\*|(\d+)(?:-(\d+))?)(?:\/(\d+))?$/)
    if (!m) return null
    const start = m[1] ? Number(m[1]) : lo, end = m[1] ? Number(m[2] ?? m[1]) : hi, step = Number(m[3] ?? 1)
    if (start < lo || start > end || end > hi || !step) return null
    for (let v = start; v <= end; v += step) out.add(v)
  }
  return [...out].sort((a, b) => a - b)
}

/** Cron: 0 or 7 is Sunday; with both day and weekday set, either matches. */
export function cronRuns(expr: string, count = 3, after = new Date()): Date[] {
  const fields = expr.trim().split(/\s+/)
  if (fields.length !== 5) return []
  const sets = CRON_RANGES.map(([lo, hi], i) => cronField(fields[i], lo, hi))
  if (sets.some(s => !s)) return []
  const [minutes, hours, mdays, months, weekdays] = sets as number[][]
  const wdays = weekdays.map(d => d % 7), either = fields[2] !== '*' && fields[4] !== '*'
  const out: Date[] = [], day = new Date(after)
  day.setHours(0, 0, 0, 0)
  for (let i = 0; i < 4 * 366 && out.length < count; i++, day.setDate(day.getDate() + 1)) {
    const inMonth = mdays.includes(day.getDate()), inWeek = wdays.includes(day.getDay())
    if (!months.includes(day.getMonth() + 1) || !(either ? inMonth || inWeek : inMonth && inWeek)) continue
    for (const h of hours) for (const m of minutes) {
      const at = new Date(day)
      at.setHours(h, m)
      if (at > after && out.length < count) out.push(at)
    }
  }
  return out
}

export const GITHUB_EVENTS = [
  { value: 'pull_request', label: 'a pull request opened', said: 'pull request opened' },
  { value: 'labeled', label: 'a label added', said: 'label added' },
  { value: 'review_requested', label: 'its review asked for', said: 'its review asked for' },
  { value: 'issues', label: 'an issue opened', said: 'issue opened' },
  { value: 'push', label: 'a push to main', said: 'push to main' },
] as const

const FIELD_LABELS: Record<string, string> = {
  number: 'Pull request number', 'pull_request.number': 'Pull request number', 'pull_request.html_url': 'Pull request link',
  'pull_request.title': 'Pull request title', 'issue.number': 'Issue number', 'issue.title': 'Issue title', 'issue.html_url': 'Issue link',
  'repository.full_name': 'Repository (owner/name)', 'review.html_url': 'Review link', 'review.user.login': 'Reviewer',
  'pusher.name': 'Who pushed', compare: 'Compare link', action: 'Action',
}
/** A name as an owner: "Maya’s", "Release notes’". */
export const owned = (name: string): string => `${name}’${/s$/i.test(name) ? '' : 's'}`

/** A prompt field as a form label: GitHub's common ones in words, any other as written. */
export const fieldLabel = (field: string): string => FIELD_LABELS[field] ?? field

export function githubLabel(g: { event: string; repo: string; label?: string }): string {
  const said = GITHUB_EVENTS.find(e => e.value === g.event)?.said ?? g.event
  return `GitHub · ${g.label ? `label “${g.label}” added` : said} in ${g.repo || 'a repo'}`
}

// This file is a leaf (tests load it alone), so it cannot import TeamsConnect/model's
// isTeamsChannel; the rule is the same one line: a Teams channel id starts with 19:.
const isTeamsChannel = (id: string | undefined) => !!id?.startsWith('19:')

type Place = Pick<TriggerConfig, 'channel_id' | 'channel_name' | 'app'>
const APP_NAMES: Record<string, string> = { slack: 'Slack', teams: 'Teams' }

/** A trigger's channel as people read it: `#support`, `Engineering › General`, any channel, or any
 *  Teams channel when an Anywhere trigger is limited to one app (`app`). */
export function channelText(c: Place): string {
  if (c.channel_id === '*') return c.app && APP_NAMES[c.app] ? `any ${APP_NAMES[c.app]} channel` : 'any channel'
  return isTeamsChannel(c.channel_id) ? c.channel_name || 'a Teams channel' : `#${c.channel_name || c.channel_id || 'channel'}`
}

/** The same, with the app it is in: `Slack · #support`, `Teams · Engineering › General`, `Teams · any channel`. */
export function placeLabel(c: Place): string {
  if (c.channel_id === '*') return c.app && APP_NAMES[c.app] ? `${APP_NAMES[c.app]} · any channel` : 'any channel'
  return `${isTeamsChannel(c.channel_id) ? 'Teams' : 'Slack'} · ${channelText(c)}`
}

/** The app a trigger listens in, for its logo; undefined for a schedule, a plain webhook or any app. */
export function triggerApp({ kind, config: c }: Pick<AgentTrigger, 'kind' | 'config'>): 'slack' | 'teams' | 'github' | undefined {
  if (kind === 'schedule') return undefined
  if (kind === 'webhook') return c.github ? 'github' : undefined
  if (isTeamsChannel(c.channel_id)) return 'teams'
  if (c.channel_id === '*') return c.app === 'teams' || c.app === 'slack' ? c.app : undefined
  return c.channel_id ? 'slack' : undefined
}

/** The name people @ where the trigger listens: the Teams bot's in Teams, else Slack's. */
export const handleFor = (c: Pick<TriggerConfig, 'channel_id' | 'app'>, bot: string, teamsBot = bot) =>
  isTeamsChannel(c.channel_id) || (c.channel_id === '*' && c.app === 'teams') ? teamsBot : bot

/** `bot`: the handle people write in Slack -- the page's kind's (`SlackConnect/useSlack.pageHandle`);
 *  `teamsBot`: the Teams bot's name. */
export function triggerLabel(t: AgentTrigger, bot = 'varic', teamsBot = bot): string {
  if (t.kind === 'schedule') return scheduleLabel(t.config)
  if (t.kind === 'router') return 'Router'
  if (t.kind === 'webhook') return t.config.github ? githubLabel(t.config.github) : 'Webhook'
  const where = !t.config.channel_id && !t.config.channel_name ? 'a channel not chosen yet' : channelText(t.config)
  return t.kind === 'watch' ? `Watching ${where}` : `${t.kind === 'mention' ? `@${handleFor(t.config, bot, teamsBot)}` : 'Message match'} in ${where}`
}

/** How a Slack trigger's runs answer, when not the usual way; '' otherwise. */
export function slackManner(t: Pick<AgentTrigger, 'kind' | 'config'>): string {
  const own = t.kind === 'watch' && t.config.own_chats, quiet = (t.kind === 'watch' || t.kind === 'match') && t.config.quiet
  if (quiet) return `${own ? 'A chat per message; works' : 'Works'} quietly, no reply in the thread`
  return own ? 'A chat per message, answered in its thread' : ''
}

export const triggerName = (t: AgentTrigger, bot = 'varic', teamsBot = bot) => {
  const prompt = t.config.prompt?.trim().slice(0, 80)
  return `${triggerLabel(t, bot, teamsBot)} for ${t.agent_name}, trigger ${t.id}${prompt ? `: ${prompt}` : ''}`
}

export function stamp(iso: string | null, now = new Date()): string {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleString([], { ...(d.toDateString() !== now.toDateString() && { month: 'short', day: 'numeric' }), hour: 'numeric', minute: '2-digit' })
}

const family = (k: AgentTrigger['kind']) => k === 'match' || k === 'watch' ? 'match' : k === 'mention' || k === 'router' ? 'mention' : ''

export function clashes(all: AgentTrigger[], kind: AgentTrigger['kind'], channel: string | undefined, self?: number): AgentTrigger[] {
  if (!family(kind) || !channel) return []
  return all.filter(o => o.id !== self && o.enabled && family(o.kind) === family(kind)
    && (o.config.channel_id === channel || o.config.channel_id === '*' || channel === '*'))
}

export const CLASH_RULE = 'Only one runs per message: a reply in a thread goes to the agent already answering it; otherwise a trigger naming the channel beats “any channel”, then a router, then the newest.'

/** The next `count` runs of a days-and-time schedule, as short local times. */
export function nextRuns(days: string[], time: string, count = 3): string {
  const [h, m] = time.split(':').map(Number), out: Date[] = []
  for (let i = 0, d = new Date(); out.length < count && i < 15; i++, d = new Date(Date.now() + i * 86400000)) {
    const at = new Date(d); at.setHours(h, m, 0, 0)
    if (days.includes(WEEK[(at.getDay() + 6) % 7]) && at.getTime() > Date.now()) out.push(at)
  }
  return out.map(d => d.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })).join(' · ')
}
