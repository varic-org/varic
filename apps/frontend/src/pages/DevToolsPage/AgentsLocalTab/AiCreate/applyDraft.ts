// What a proposed setup changes on the agent: one PATCH, the triggers it lacks, and which inspector
// sections that touched. Pure, so the node tests run it.
import type { AgentInput, AgentRule, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentDraft, DraftQuestion, DraftTrigger } from '../../../../services/agentsDraftService'
import type { TriggerConfig, TriggerInput, TriggerKind } from '../../../../services/agentsTriggerTypes'
import type { Question } from '../../ChatTab/helpers'

type Saved = Pick<LocalAgent, keyof AgentInput>
type Applied = Pick<LocalAgent, 'id' | 'rules' | 'project_id'>

const SLACK = ['mention', 'match', 'watch']
/** Taken as the AI set them, when it set them. */
const KEPT = ['network', 'sandbox', 'worktree', 'repos', 'sources', 'posts_to', 'rules', 'effort', 'approvals'] as const
/** `v` with every object's keys in one order, to compare what two writers made. */
export const ordered = (v: unknown): unknown => Array.isArray(v) ? v.map(ordered)
  : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a < b ? -1 : 1).map(([k, x]) => [k, ordered(x)])) : v
export const same = (a: unknown, b: unknown) => JSON.stringify(ordered(a)) === JSON.stringify(ordered(b))

const FORM: (keyof AgentInput)[] = ['name', 'instructions', 'model', 'provider', 'effort', 'tools', 'repos', 'sources', 'posts_to', 'network', 'sandbox',
  'worktree', 'approvals', 'rules', 'proactive', 'proactive_tz', 'project_id', 'workspace_id']
/** The agent's settings as the draft turn reads them. */
export const formOf = (agent: Saved): Partial<AgentInput> => Object.fromEntries(FORM.map(k => [k, agent[k]]))

/** A trigger an apply made: the server's config, and the draft's it came from. */
export interface Made { id: number; kind: TriggerKind; config: TriggerConfig; asked: TriggerConfig }
type Existing = DraftTrigger & { id?: number; enabled?: boolean }

export type Channels = Record<string, { id: string; name: string }>

/** The draft's triggers, each Slack one without a channel put in the one picked for it. `key` names
 *  such a trigger by what it does, so the pick outlives a reload and a revised draft. */
export function placeTriggers(draft: AgentDraft, channels: Channels): { trigger: DraftTrigger; key?: string }[] {
  const seen = new Map<string, number>()
  return (draft.triggers ?? []).map(trigger => {
    if (!SLACK.includes(trigger.kind) || trigger.config.channel_id) return { trigger }
    const what = JSON.stringify(ordered({ ...trigger.config, kind: trigger.kind }))
    const nth = (seen.get(what) ?? 0) + 1
    seen.set(what, nth)
    const key = `${what}#${nth}`, channel = channels[key]
    return { key, trigger: channel ? inChannel(trigger, channel) : trigger }
  })
}

/** The draft with those picks in it. */
export const placed = (draft: AgentDraft, channels: Channels): AgentDraft =>
  draft.triggers ? { ...draft, triggers: placeTriggers(draft, channels).map(t => t.trigger) } : draft

export const inChannel = (t: DraftTrigger, c: { id: string; name: string }): DraftTrigger =>
  ({ kind: t.kind, config: { ...t.config, channel_id: c.id, channel_name: c.name } })

export const sameRule = (a: AgentRule, b: AgentRule) => a.pattern === b.pattern && a.action === b.action

/** The draft's rules, with every Block rule the agent has now that nobody asked to remove. */
const withBlocks = (rules: AgentRule[], now: AgentRule[], unblock: string[] = []): AgentRule[] =>
  [...now.filter(r => r.action === 'block' && !unblock.includes(r.pattern) && !rules.some(x => sameRule(x, r))), ...rules]

/** What applying `draft` to `agent` as it is now saves. `keepInstructions`: the person keeps what
 *  they wrote. `made`: the triggers earlier applies made; those still as made, off until Save and
 *  start, are the AI's, and this apply replaces them. `starts`: every trigger it has afterwards, those waiting for a channel too. */
export function applyDraft(draft: AgentDraft, agent: Applied, existing: Existing[], keepInstructions = false, made: Made[] = []) {
  const patch: Partial<AgentInput> = Object.fromEntries(KEPT.filter(k => draft[k] !== undefined).map(k => [k, draft[k]]))
  if (draft.name?.trim()) patch.name = draft.name.trim()
  if (draft.instructions?.trim() && !keepInstructions) patch.instructions = draft.instructions.trim()
  if (draft.tools?.length) patch.tools = draft.tools
  if (draft.model) {
    patch.model = draft.model
    if (draft.provider) patch.provider = draft.provider
  }
  if (draft.rules) patch.rules = withBlocks(draft.rules, agent.rules ?? [], draft.unblock)
  if (agent.project_id === null) delete patch.worktree  // no repo to branch
  const ours = made.filter(m => existing.some(e => e.id === m.id && !e.enabled && e.kind === m.kind && same(e.config, m.config)))
  const theirs = existing.filter(e => !ours.some(m => m.id === e.id))
  const proposed: DraftTrigger[] = draft.triggers ?? ours.map(m => ({ kind: m.kind, config: m.asked }))
  const wanted = proposed.filter(t => !theirs.some(e => e.kind === t.kind && same(e.config, t.config)))
  const keep = ours.filter(m => wanted.some(t => t.kind === m.kind && same(t.config, m.asked)))
  const remove = ours.filter(m => !keep.includes(m))
  const fresh = wanted.filter(t => !keep.some(m => m.kind === t.kind && same(t.config, m.asked)))
  // A Slack trigger with no channel would never fire: it waits for the person to pick one.
  const triggers: TriggerInput[] = fresh.filter(t => !SLACK.includes(t.kind) || t.config.channel_id)
    .map(t => ({ agent_id: agent.id, kind: t.kind, config: t.config, enabled: false }))
  return { patch, triggers, keep, remove, starts: [...theirs, ...keep, ...fresh] }
}

const SECTION: Partial<Record<keyof AgentInput, string>> = {
  tools: 'Can touch', network: 'Can touch', sandbox: 'Can touch', worktree: 'Can touch', approvals: 'Can touch', rules: 'Can touch',
  sources: 'Sources', posts_to: 'Posts to', model: 'Model', provider: 'Model', effort: 'Model', repos: 'Can touch',
}

/** The inspector sections whose value the patch (and new triggers) change. */
export function changedSections(agent: Saved, patch: Partial<AgentInput>, triggers: number): string[] {
  const out = new Set<string>()
  for (const [k, v] of Object.entries(patch)) {
    const section = SECTION[k as keyof AgentInput]
    if (section && !same(agent[k as keyof AgentInput] ?? null, v ?? null)) out.add(section)
  }
  if (triggers) out.add('Starts when')
  return [...out]
}

const POSITIONAL = 'abcdefghij'

/** The server's questions in the chat block's shape: options without an id get one by position. */
export const toQuestions = (qs: DraftQuestion[]): Question[] => qs.map((q, i) => ({
  id: q.id || `q${i + 1}`, text: q.text, multi: !!q.multi, ...(q.kind && { kind: q.kind }),
  options: q.options.map((o, j) => ({ id: o.id || POSITIONAL[j], label: o.label, recommended: !!o.recommended, evidence: o.evidence ?? '' })),
}))
