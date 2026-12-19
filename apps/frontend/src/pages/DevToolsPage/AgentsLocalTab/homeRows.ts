// The Agents Home, from today's data alone: each agent's last outcome (its `last_turn`), whether it
// needs the person (failed, can't run, waiting on an approval), its last 7 days, and the summary.
import type { AgentStep, AgentUsageReport, LocalAgent } from '../../../services/agentsLocalTypes'
import type { Setup } from './AgentSetup'
import { NEEDS_APPROVAL, outcome } from './runRows'
import { pendingApprovals, stepLabel } from './turnPresentation'

export interface HomeFlag { tone: 'warning' | 'danger'; label: string }

const ENGINE = { claude: 'claude CLI', codex: 'codex CLI', pi: 'Pi engine' }

/** Why it can't run, short enough for a row. */
export function setupShort(s: Setup): string {
  if (s.kind === 'choose') return 'no model chosen'
  if (s.kind === 'engine') return `${ENGINE[s.harness]} not installed`
  return s.server ? 'your server isn’t connected' : `no ${s.provider.replace(/^an? /, '')} login`
}

/** What it needs from the person, most urgent first; null when nothing. */
export function flagOf(agent: Pick<LocalAgent, 'working' | 'waiting' | 'last_turn'>, setup: Setup | null, approval: boolean): HomeFlag | null {
  if (approval || agent.waiting) return { tone: 'warning', label: NEEDS_APPROVAL }
  if (setup) return { tone: 'warning', label: `Can’t run: ${setupShort(setup)}` }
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

/** The line under the sentence: what it is doing now, else how its last run ended. */
export function outcomeLine(agent: Pick<LocalAgent, 'working' | 'waiting' | 'last_turn'>, now?: string): string {
  if (agent.waiting) return `Now · ${NEEDS_APPROVAL.toLowerCase()}`
  if (agent.working) return now ?? 'Now · working'
  const last = agent.last_turn
  return last ? `Last: ${outcome(last)}` : 'No runs yet'
}

/** The 7 daily bars and the success rate; null usage (not read) draws nothing. */
export function week(usage: AgentUsageReport | null | undefined): { days: AgentUsageReport['daily']; pct: string; tip: string } | null {
  if (!usage) return null
  const { runs, failed } = usage.totals
  return { days: usage.daily, pct: runs ? `${Math.round((runs - failed) / runs * 100)}%` : '—',
    tip: `Last 7 days: ${runs} ${runs === 1 ? 'run' : 'runs'}, ${failed} failed` }
}

export function homeSummary(agents: number, working: number, needYou: number): string {
  return `${agents} ${agents === 1 ? 'agent' : 'agents'} · ${working} working${needYou ? ` · ${needYou} need${needYou === 1 ? 's' : ''} you` : ''}`
}

/** "Untitled agent", else the first "Untitled agent N" no agent has (names are unique, any case; R565). */
export function untitledName(names: string[]): string {
  const taken = new Set(names.map(n => n.trim().toLowerCase()))
  const base = 'Untitled agent'
  if (!taken.has(base.toLowerCase())) return base
  for (let n = 2; ; n++) if (!taken.has(`${base} ${n}`.toLowerCase())) return `${base} ${n}`
}
