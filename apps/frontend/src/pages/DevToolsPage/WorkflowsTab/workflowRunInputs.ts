/** What a workflow ASKS FOR before it runs: the declared inputs on the trigger,
 *  the payload built from the answers, and the PR-reference parsing both the run
 *  popover and the trigger inspector share.
 */
import type { WorkflowNode } from '../../../services/workflowService'

// Does running this workflow need a PR number first? True for a manual.pr trigger
// or any node that reads a PR diff — the PR is a run-time INPUT, never node config.
// ONE copy of the rule on purpose: the builder's ▶ Run and the listing row's ▶ Run
// both call it, so a new PR-bearing capability can never start asking in one place
// and silently fire without a PR in the other.
// Shape note: a saved definition nests the builder's cfg under `config.cfg`, while
// looser/older nodes carry the same keys flat on `config` (and `capability` is also
// a top-level field). Read all of them rather than trusting one layout.
/** What a workflow asks for before it runs.
 *
 *  The trigger used to carry ONE hardcoded PR field, so every variant of a workflow was a
 *  COPY of it — and the copies drift. Inputs are declared on the trigger now, bound as
 *  `{{ trigger.<name> }}`, and the Run dialog builds itself from the declaration.
 *
 *  The PR field is not special-cased away: a graph that needs a PR and declares nothing
 *  gets the PR input synthesized here, so today's behaviour is a CASE of the general rule
 *  rather than a second path beside it. Two paths is how the old one drifted.
 */
export type RunInput = { name: string; label: string; required: boolean; kind: 'pr' | 'text' | 'number' }

export const PR_INPUT: RunInput = { name: 'pr_number', label: 'PR number or URL', required: true, kind: 'pr' }

export function declaredInputs(nodes: WorkflowNode[]): RunInput[] {
  const trg = nodes.find(n => n.type === 'trigger')
  const cfg = ((trg?.config ?? {}) as Record<string, unknown>).cfg as Record<string, unknown> | undefined
  let declared: RunInput[] = []
  try {
    const raw = JSON.parse(String(cfg?.inputs ?? '[]')) as unknown[]
    declared = raw.filter(Boolean).map(r => {
      const o = r as Record<string, unknown>
      const name = String(o.name ?? '').trim()
      return {
        name,
        label: String(o.label ?? '').trim() || name,
        required: o.required === true || String(o.required ?? '') === 'true',
        kind: (o.kind === 'pr' || o.kind === 'number' ? o.kind : 'text') as RunInput['kind'],
      }
    }).filter(i => i.name)
  } catch { declared = [] }
  if (declared.length) return declared
  return workflowNeedsPr(nodes) ? [PR_INPUT] : []
}

/** The trigger payload for a set of answers, or the first reason it is not runnable. */
export function payloadFor(inputs: RunInput[], values: Record<string, string>):
  { payload: Record<string, unknown> } | { error: string } {
  const payload: Record<string, unknown> = {}
  for (const i of inputs) {
    const raw = (values[i.name] ?? '').trim()
    if (!raw) {
      // A required input left blank must REFUSE, not run with a hole: the node that
      // needed it fails halfway through, after the earlier steps have already been paid
      // for. Fail before spending anything.
      if (i.required) return { error: `${i.label} is required.` }
      continue
    }
    if (i.kind === 'pr') {
      const parsed = parsePrRef(raw)
      if (!parsed) return { error: `${i.label}: enter a PR number or a github.com/…/pull/… URL` }
      payload[i.name] = parsed.number
    } else if (i.kind === 'number') {
      const n = Number(raw)
      if (!Number.isFinite(n)) return { error: `${i.label} must be a number.` }
      payload[i.name] = n
    } else {
      payload[i.name] = raw
    }
  }
  return { payload }
}

export function workflowNeedsPr(nodes: WorkflowNode[]): boolean {
  return nodes.some(n => {
    const c = (n.config ?? {}) as Record<string, unknown>
    const inner = (c.cfg && typeof c.cfg === 'object' ? c.cfg : {}) as Record<string, unknown>
    const get = (k: string) => inner[k] ?? c[k]
    const sub = String(get('sub') ?? '')
    if (n.type === 'trigger') {
      const key = get('trigger') ?? TRIGGER_OPTIONS.find(o => o.sub === sub)?.key
      if (key === 'manual.pr') return true
    }
    // Keep this set in lockstep with ReadExec's own tuple: `pr.comments` raises
    // "needs a PR number" exactly like `pr.diff`, so omitting it fired a real run
    // that was guaranteed to die at the fetch node.
    const cap = String(n.capability ?? get('capability') ?? '')
    return cap === 'pr.diff' || cap === 'pr.comments'
      || sub.includes('pr.diff') || sub.includes('pr.comments')
  })
}

// R11: launch_run node subtitle reflecting the chosen delivery. A bound base
// ({{ … }}) in branch mode is the fix-in-place shape — name it honestly.
export const isBoundBase = (base: string) => base.trimStart().startsWith('{{')
export function launchRunSub(mode: 'pr' | 'branch', base: string, defaultBranch: string): string {
  if (mode === 'branch' && isBoundBase(base)) return `agent · fix in place → ${base.trim()}`
  const b = base || defaultBranch
  if (mode === 'branch') return `agent · objective → branch off ${b || 'base'}`
  return b ? `agent · objective → PR → ${b}` : 'agent · objective → PR'
}

// ─── "Run for a PR" popover — a manual.pr run asks for the PR number ─────────
// A pinned PR (trigger cfg.pr) or a pasted github.com/…/pull/N URL both work.
export function parsePrRef(input: string): { number: number; repo?: string } | null {
  const t = input.trim()
  if (!t) return null
  if (/^\d+$/.test(t)) return { number: parseInt(t, 10) }
  const m = /github\.com\/([^/\s]+)\/([^/\s]+)\/pull\/(\d+)/.exec(t)
  if (m) return { number: parseInt(m[3], 10), repo: `${m[1]}/${m[2]}` }
  return null
}

// A pasted URL carrying a repo that isn't the project's GitHub connection repo.
// A bare PR number (no repo) is never a mismatch. Shared by the run-for-PR
// popover and the trigger inspector so the two can't drift.
export function prRefRepoMismatch(parsed: ReturnType<typeof parsePrRef>, connRepo: string): boolean {
  return !!(parsed?.repo && connRepo && parsed.repo.toLowerCase() !== connRepo.toLowerCase())
}

export const TRIGGER_OPTIONS: { key: string; opt: string; label: string; sub: string; deprecated?: boolean }[] = [
  { key: 'pr.opened', opt: 'A PR is opened', label: 'When a PR is opened', sub: 'GitHub · pr.opened' },
  { key: 'pr.review_requested', opt: 'I am assigned as a reviewer', label: 'When I am assigned as a reviewer', sub: 'GitHub · review_requested' },
  // DEPRECATED 2026-12-11 — Slack is answered by the Slack helper agent, not a workflow. Kept
  // so a graph already on it still renders; the picker never offers it (`deprecated`).
  { key: 'slack.mention', opt: '@varic is mentioned in Slack', label: 'When @varic is mentioned in Slack', sub: 'Slack · mention', deprecated: true },
  { key: 'cron', opt: 'On a schedule (cron)', label: 'On a schedule', sub: 'Schedule · cron' },
  { key: 'manual', opt: 'Manually', label: 'Run manually', sub: 'Manual' },
  { key: 'manual.pr', opt: 'Manually, for a PR', label: 'Run manually · PR #', sub: 'Manual · pr_number' },
  { key: 'extension.build', opt: 'A page is marked up in the browser', label: 'A page was marked up', sub: 'Extension · Build' },
]
