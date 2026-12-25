// An agent's runs as its Activity table shows them, from today's data alone: its turns (newest
// first), its triggers, and the usage report's recent runs, joined on the turn.
import type { AgentTurn, AgentUsageRun, TurnStatus } from '../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { triggerLabel } from './triggerPresentation'
import { HIDDEN, isHidden } from '../../../utils/connectionAccess'

/** One page of `/turns/`: the newest this many show first, older pages load on demand. */
export const RUN_CAP = 50

/** What "Run it now" (and a new agent's Save and start) asks. */
export const RUN_NOW = 'Do your job once now, as your instructions say.'

export interface RunRow {
  id: number
  session: number
  status: TurnStatus
  /** Who or what started it. */
  by: string
  /** Started by a trigger, Slack or the scheduled check: not typed by a person. */
  trigger: boolean
  outcome: string
  input: number | null
  output: number | null
  /** Only when the vendor reported cached tokens. */
  cachedPct: number | null
  /** USD from the usage report; null when unknown, with `costTip` saying why. */
  cost: number | null
  costTip: string
  started_at: string | null
  ended_at: string | null
  stopping?: boolean
}

export type RunFilter = 'all' | 'failed' | 'trigger'

export function slackOrigin(origin: string) {
  const m = origin.match(/^Slack\s+(#[^·]+|DM)(?:\s*·\s*(.*))?$/)
  return m ? { channel: m[1].trim(), who: m[2] ?? '' } : null
}

export const firstLine = (text: string) => text.replace(/[#*`>_]/g, '').split('\n').map(l => l.trim()).find(Boolean) ?? ''

function startedBy(t: AgentTurn, triggers: AgentTrigger[] | null, bot: string): string {
  if (t.origin === 'proactive') return 'Scheduled check'
  if (t.source === 'ui') return 'You'
  if (t.source === 'cli') return 'CLI'
  const slack = slackOrigin(t.origin)
  if (slack) return slack.who ? `${slack.who} in ${slack.channel}` : `Slack ${slack.channel}`
  const trigger = triggers?.find(x => x.id === t.trigger_id)
  if (trigger?.config.github && t.origin.startsWith('GitHub ')) return t.origin
  if (t.origin.startsWith('Run with ')) return t.origin  // a person started the trigger by hand
  if (t.by && !trigger) return t.origin ? `${t.by} · ${t.origin}` : t.by
  return trigger ? triggerLabel(trigger, bot) : t.origin ? `Trigger · ${t.origin}` : 'A trigger'
}

/** What a run paused on an approval is called everywhere. */
export const NEEDS_APPROVAL = 'Needs approval'

export function outcome(t: Pick<AgentTurn, 'status' | 'waiting' | 'error' | 'final_text' | 'hidden_by'>): string {
  if (t.status === 'running') return t.waiting ? NEEDS_APPROVAL : 'Working…'
  if (t.status === 'queued') return 'Queued, waiting to start'
  if (t.status === 'cancelled') return 'Stopped'
  if (isHidden(t)) return t.status === 'failed' ? 'Failed' : HIDDEN.outcome
  if (t.status === 'failed') { const why = firstLine(t.error); return why ? `Failed: ${why}` : 'Failed' }
  const said = firstLine(t.final_text)
  return !said ? 'No answer' : /^NOTHING\b/i.test(said) ? 'Nothing to raise' : said
}

function priced(t: AgentTurn, run: AgentUsageRun | undefined): Pick<RunRow, 'cost' | 'costTip'> {
  if (t.status === 'running' || t.status === 'queued') return { cost: null, costTip: '' }
  if (!run) return { cost: null, costTip: 'Cost shows for the 25 most recent runs of the last 7 days; see Usage.' }
  return run.cost_usd === null ? { cost: null, costTip: 'No price known for this model.' } : { cost: run.cost_usd, costTip: '' }
}

/** `bot`: the handle people write in Slack, for a trigger's label. */
export function runRows(turns: AgentTurn[], triggers: AgentTrigger[] | null, recent: AgentUsageRun[], bot = 'varic'): RunRow[] {
  const byTurn = new Map(recent.filter(r => r.turn_id !== null).map(r => [r.turn_id, r]))
  return turns.map(t => {
    const u = t.usage ?? {}
    // A build that failed is a failed run, whatever the agent's own turn ended as.
    const lost = !!t.build_failed && t.status === 'done'
    return { id: t.id, session: t.session, status: lost ? 'failed' : t.status, by: startedBy(t, triggers, bot),
      trigger: t.source === 'trigger' || t.origin === 'proactive', outcome: lost ? t.build_failed! : outcome(t),
      input: u.input ?? null, output: u.output ?? null,
      cachedPct: u.cached !== undefined && u.input ? Math.round(u.cached / u.input * 100) : null,
      ...priced(t, byTurn.get(t.id)), started_at: t.started_at, ended_at: t.ended_at, stopping: t.stopping }
  })
}

export const filterRuns = (rows: RunRow[], f: RunFilter) =>
  f === 'failed' ? rows.filter(r => r.status === 'failed') : f === 'trigger' ? rows.filter(r => r.trigger) : rows

export const runCounts = (rows: RunRow[]): Record<RunFilter, number> =>
  ({ all: rows.length, failed: filterRuns(rows, 'failed').length, trigger: filterRuns(rows, 'trigger').length })
