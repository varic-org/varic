import type { AgentTrigger, TriggerFire } from '../../../services/agentsTriggerTypes'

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

export function scheduleLabel(c: { at?: string; every?: number; cron?: string; days?: string[]; time?: string }): string {
  if (c.at) return `Once at ${new Date(c.at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`
  if (c.every) return c.every % 60 === 0 ? `Every ${c.every / 60} h` : `Every ${c.every} min`
  if (c.cron) return `Cron ${c.cron}`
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
  { value: 'issues', label: 'an issue opened', said: 'issue opened' },
  { value: 'push', label: 'a push to main', said: 'push to main' },
] as const

export function githubLabel(g: { event: string; repo: string }): string {
  return `GitHub · ${GITHUB_EVENTS.find(e => e.value === g.event)?.said ?? g.event} in ${g.repo || 'a repo'}`
}

/** `bot`: the handle people write in Slack -- the page's kind's (`SlackConnect/useSlack.pageHandle`). */
export function triggerLabel(t: AgentTrigger, bot = 'varic'): string {
  if (t.kind === 'schedule') return scheduleLabel(t.config)
  if (t.kind === 'router') return 'Router'
  if (t.kind === 'webhook') return t.config.github ? githubLabel(t.config.github) : 'Webhook'
  if (t.kind === 'watch') return `Watching #${t.config.channel_name || 'channel'}`
  return `${t.kind === 'mention' ? `@${bot}` : 'Message match'} in ${t.config.channel_id === '*' ? 'any channel' : `#${t.config.channel_name || 'channel'}`}`
}

export const triggerName = (t: AgentTrigger, bot = 'varic') => {
  const prompt = t.config.prompt?.trim().slice(0, 80)
  return `${triggerLabel(t, bot)} for ${t.agent_name}, trigger ${t.id}${prompt ? `: ${prompt}` : ''}`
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
