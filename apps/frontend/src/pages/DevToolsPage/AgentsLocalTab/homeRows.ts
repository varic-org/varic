// The Agents Home, from today's data alone: each agent's status and the line under its name, whether
// it needs the person (failed, can't run, waiting on an approval), its last 7 days, and the summary.
import type { AgentStep, AgentTurn, AgentUsageReport, LocalAgent } from '../../../services/agentsLocalTypes'
import type { Setup } from './AgentSetup'
import { NEEDS_APPROVAL, outcome } from './runRows'
import { pendingApprovals, stepLabel } from './turnPresentation'

/** `why`: the reason it can't run. */
export interface HomeFlag { tone: 'warning' | 'danger'; label: string; why?: string }

const ENGINE = { claude: 'claude CLI', codex: 'codex CLI', pi: 'Pi engine' }

/** Why it can't run, short enough for a row. */
export function setupShort(s: Setup): string {
  if (s.kind === 'choose') return 'no model chosen'
  if (s.kind === 'engine') return `${ENGINE[s.harness]} not installed`
  return s.server ? 'your server isn’t connected' : `no ${s.provider.replace(/^an? /, '')} login`
}

const CANT_RUN = 'Can’t run'

/** What it needs from the person, most urgent first; null when nothing. */
export function flagOf(agent: Pick<LocalAgent, 'working' | 'waiting' | 'last_turn'>, setup: Setup | null, approval: boolean): HomeFlag | null {
  if (approval || agent.waiting) return { tone: 'warning', label: NEEDS_APPROVAL }
  if (setup) return { tone: 'warning', label: CANT_RUN, why: setupShort(setup) }
  if (!agent.working && agent.last_turn?.status === 'failed') return { tone: 'danger', label: 'Failed' }
  return null
}

/** The running turn's latest tool step, as "Now · step N · edit app.ts". */
export function nowLine(steps: AgentStep[]): string {
  const calls = steps.filter(s => s.kind === 'tool_call')
  const last = calls[calls.length - 1]
  return last ? `Now · step ${calls.length} · ${stepLabel(last)}` : 'Now · starting'
}

export const waitsOnYou = (steps: AgentStep[]) => pendingApprovals(steps).length > 0

const upper = (s: string) => s.replace(/^./, c => c.toUpperCase())

/** The line under its name: why it needs you, what it is doing now, else what starts it. */
export function rowLine(agent: Pick<LocalAgent, 'working' | 'last_turn'>, flag: HomeFlag | null, when: string, steps?: AgentStep[]): string {
  if (flag?.label === NEEDS_APPROVAL) return (steps && pendingApprovals(steps)[0]?.text) || when
  if (flag?.why) return upper(flag.why)
  if (flag && agent.last_turn) return outcome(agent.last_turn).replace(/^Failed(: )?/, '') || when
  return agent.working ? (steps ? nowLine(steps) : 'Now · working') : when
}

export type HomeState = 'attention' | 'failed' | 'working' | 'queued' | 'done' | 'stopped' | 'idle'

/** What its row shows on the right: a chip while something is going on or wrong, else how its last run ended. */
export function rowState(agent: Pick<LocalAgent, 'working'> & { last_turn: Pick<AgentTurn, 'status'> | null }, flag: HomeFlag | null): { state: HomeState; chip?: string } {
  if (flag) return { state: flag.tone === 'danger' ? 'failed' : 'attention', chip: flag.label }
  if (agent.working) return { state: 'working', chip: agent.working > 1 ? `${agent.working} working` : 'Working' }
  const status = agent.last_turn?.status
  if (status === 'queued') return { state: 'queued', chip: 'Queued' }
  return { state: status === 'cancelled' ? 'stopped' : status ? 'done' : 'idle' }
}

/** The 7 daily bars and the success rate; null when not read, or with no runs to show. */
export function week(usage: AgentUsageReport | null | undefined): { days: AgentUsageReport['daily']; pct: string; tip: string } | null {
  if (!usage?.totals.runs) return null
  const { runs, failed } = usage.totals
  return { days: usage.daily, pct: `${Math.round((runs - failed) / runs * 100)}%`, tip: `Last 7 days: ${runs} ${runs === 1 ? 'run' : 'runs'}, ${failed} failed` }
}

/** "1 working · 2 need you"; nothing when neither. */
export function homeSummary(working: number, needYou: number): string {
  return [working && `${working} working`, needYou && `${needYou} need${needYou === 1 ? 's' : ''} you`].filter(Boolean).join(' · ')
}

/** "Untitled agent", else the first "Untitled agent N" no agent has (names are unique, any case; R565). */
export function untitledName(names: string[]): string {
  const taken = new Set(names.map(n => n.trim().toLowerCase()))
  const base = 'Untitled agent'
  if (!taken.has(base.toLowerCase())) return base
  for (let n = 2; ; n++) if (!taken.has(`${base} ${n}`.toLowerCase())) return `${base} ${n}`
}
