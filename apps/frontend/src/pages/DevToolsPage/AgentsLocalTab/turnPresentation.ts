import type { AgentStep } from '../../../services/agentsLocalTypes'

export function payloadText(payload: unknown): string {
  if (typeof payload === 'string') return payload
  if (payload && typeof payload === 'object') {
    for (const key of ['text', 'delta', 'message', 'content', 'output']) {
      const value = (payload as Record<string, unknown>)[key]
      if (typeof value === 'string') return value
    }
  }
  return JSON.stringify(payload, null, 2) ?? ''
}

export const stepCount = (n: number) => `${n} ${n === 1 ? 'step' : 'steps'}`

export function elapsed(start: string | null, end?: string | null): string {
  if (!start) return ''
  const seconds = Math.max(0, ((end ? new Date(end).getTime() : Date.now()) - new Date(start).getTime()) / 1000)
  return seconds < 60 ? `${Number(seconds.toFixed(1))}s` : `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`
}

export function pairSteps(steps: AgentStep[], finalText: string) {
  const used = new Set<number>()
  const results = new Map<number, AgentStep>()
  for (const step of steps) {
    if (step.kind !== 'tool_call') continue
    const id = (step.payload as { id?: string })?.id
    const result = steps.find(s => s.seq > step.seq && s.kind === 'tool_result' && !used.has(s.id)
      && (id ? (s.payload as { id?: string })?.id === id : s.name === step.name))
    if (result) { used.add(result.id); results.set(step.id, result) }
  }
  return steps.filter(s => !used.has(s.id) && !(s.kind === 'model_text' && payloadText(s.payload) === finalText))
    .map(step => ({ step, result: results.get(step.id), next: steps[steps.indexOf(step) + 1] }))
}

export const LABELS: Record<string, string> = { bash: 'run', powershell: 'run', shell: 'run', command_execution: 'run', grep: 'search',
  web_search: 'web search', web_fetch: 'read page', read: 'read', write: 'edit', edit: 'edit', file_change: 'edit', find: 'list', ls: 'list' }
const SHELL = /^"?[^"\s]*(powershell|pwsh|cmd|bash|sh)(\.exe)?"?\s+(-Command|-c|\/c)\s+/i

export function summarize(args: unknown): string {
  if (!args || typeof args !== 'object') return String(args ?? '')
  const a = args as { command?: unknown; changes?: { path?: string; kind?: string }[]; path?: string; pattern?: string }
  if (typeof a.command === 'string') return a.command.replace(SHELL, '').replace(/^(["'])(.*)\1$/s, '$2')
  if (Array.isArray(a.changes)) return a.changes.map(c => `${c.path?.split(/[\\/]/).pop() ?? 'file'}${c.kind ? ` (${c.kind})` : ''}`).join(', ')
  if (a.path || a.pattern) return [a.pattern && `"${a.pattern}"`, a.path].filter(Boolean).join(' in ')
  return Object.values(a).map(v => typeof v === 'string' ? v : JSON.stringify(v)).join(' · ')
}

const POST = /(?:^|__)(slack|teams)_post$/
/** A tool's name and what it was asked, in words: a post says its channel and app. */
export function toolWords(name: string, args: unknown): { label: string; what: string } {
  const app = POST.exec(name)?.[1]
  if (!app) return { label: LABELS[name.toLowerCase()] ?? name, what: summarize(args) }
  const { channel, text } = (args && typeof args === 'object' ? args : {}) as { channel?: string; text?: string }
  const to = String(channel ?? '').trim().replace(/^#/, '')
  const where = to ? `${app === 'slack' ? '#' : ''}${to} on ${app === 'slack' ? 'Slack' : 'Teams'}` : 'this thread'
  return { label: 'post', what: [where, text].filter(Boolean).join(' · ') }
}

/** A tool call in a few words: "edit app.ts". */
export function stepLabel(step: AgentStep): string {
  const p = step.payload as { args?: unknown; arguments?: unknown } | null
  const said = toolWords(step.name, p?.args ?? p?.arguments ?? step.payload)
  const what = said.what.split('\n')[0]
  return `${said.label}${what ? ` ${what.length > 48 ? `${what.slice(0, 47)}…` : what}` : ''}`
}

// `once`: codex asked for more access than its sandbox gives. That card asks every time, so a rule
// could not answer it.
/** `tool`: the tool the run wants to use, as the run names it. */
export type Ask = { id: string; tool: string; text: string; full?: string; why?: string; detail?: string; once?: boolean; kinds?: string[] }

export function pendingApprovals(steps: AgentStep[]): Ask[] {
  const answered = new Set(steps.filter(s => s.kind === 'approval_result').map(s => (s.payload as { id: string }).id))
  return steps.filter(s => s.kind === 'approval').map(s => ({ ...(s.payload as Omit<Ask, 'tool'>), tool: s.name })).filter(a => !answered.has(a.id))
}

const DAY = 86400000
/** When, short: a time today, Yesterday, a weekday this week, else a date. */
export function when(iso: string, now = Date.now()) {
  const d = new Date(iso), age = now - d.getTime(), today = new Date(now)
  if (today.toDateString() === d.toDateString()) return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  if (age < 2 * DAY && new Date(now - DAY).toDateString() === d.toDateString()) return 'Yesterday'
  if (age < 7 * DAY) return d.toLocaleDateString([], { weekday: 'short' })
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' })
}

type Ran = { id: number; usage?: { model?: string } | null; settings?: { model?: string; provider?: string } | null }
/** The replies that ran on another model than the one before them: turn id -> the model it
 *  changed to. A turn that names no model (an undo, one not started) changes nothing. */
export function modelChanges(turns: Ran[]): Map<number, { model: string; provider?: string }> {
  const out = new Map<number, { model: string; provider?: string }>()
  let last = ''
  for (const t of turns) {
    const model = t.usage?.model || t.settings?.model || ''
    if (!model) continue
    if (last && model !== last) out.set(t.id, { model, provider: t.settings?.provider })
    last = model
  }
  return out
}

/** The model the newest reply that names one ran on; '' with none. */
export const lastModel = (turns: Ran[]) => turns.reduce((m, t) => t.usage?.model || t.settings?.model || m, '')
