/** What a step HANDS ON. The declared-shape layer (a line-for-line mirror of the
 *  engine's `shapes.parse_fields`), the bindings a later step may address, what a
 *  run will cost in model calls, and the links that will not resolve.
 */
import type { Edge } from '@xyflow/react'
import type { Skill } from '../../../services/skillService'
import type { NType, StageNodeT } from './workflowCanvas'
import { parseList } from './workflowCanvas'

// the output fields each node type exposes for {{ binding }} into later steps
export const OUTPUT_FIELDS: Partial<Record<NType, { key: string; label: string }[]>> = {
  trigger: [{ key: 'pr_number', label: 'PR number' }, { key: 'repo', label: 'repo' }, { key: 'branch', label: 'branch' }, { key: 'title', label: 'PR title' }],
  query: [{ key: 'rows', label: 'rows' }, { key: 'count', label: 'row count' }],
  read: [{ key: 'diff', label: 'diff' }, { key: 'content', label: 'file content' }, { key: 'repo', label: 'repo' }, { key: 'number', label: 'PR number' }, { key: 'head_branch', label: 'PR head branch' }, { key: 'comments', label: 'review comments' }],
  agent: [{ key: 'output', label: 'result' }],
  llm: [{ key: 'outcome', label: 'outcome' }],
  action: [{ key: 'url', label: 'posted URL' }],
  loop: [{ key: 'iterations', label: 'iteration count' }],
  launch_run: [{ key: 'pr_url', label: 'PR link' }, { key: 'branch', label: 'branch' }, { key: 'run_status', label: 'run status' }, { key: 'ticket_id', label: 'ticket' }],
}
export type RefOpt = { token: string; label: string }
// refs available to a node = the output fields of every step that can reach it
// A declared shape, parsed the way the engine parses it (orchestrator/shapes.py): a name
// ending in `[]` is a LIST; the FIRST one is the container and the plain entries after it
// describe one of its items. Without this the canvas cannot offer what a skill returns, so
// a graph the product SEEDS could not be rebuilt by hand — which makes the builder a lie.
export type ShapeField = { name: string; type?: string }
export type ParsedShape = { container?: string; item: ShapeField[]; extras: ShapeField[]; scalars: ShapeField[] }
/** Line-for-line mirror of `shapes.parse_fields` (orchestrator/shapes.py). It has to be:
 *  a shape read differently on the two sides means the canvas offers a binding the engine
 *  cannot resolve. The subtle clause is `&& !scalars.length` — a `name[]` that follows a
 *  plain scalar is a SECOND top-level list, not the container. */
export function parseShape(returns: unknown[]): ParsedShape {
  const out: ParsedShape = { item: [], extras: [], scalars: [] }
  ;(returns || []).forEach(raw => {
    const [head, ...rest] = String(raw).split(':')
    const name = head.trim(), type = rest.join(':').trim() || undefined
    if (name.endsWith('[]')) {
      const key = name.slice(0, -2)
      if (out.container === undefined && !out.scalars.length) out.container = key
      else out.extras.push({ name: key, type })
    } else if (out.container === undefined) out.scalars.push({ name, type })
    else out.item.push({ name, type })
  })
  return out
}
export function shapeOf(skills: Skill[], cfgSkills?: string): ParsedShape {
  const merged: unknown[] = []
  parseIds(cfgSkills).forEach(id => merged.push(...(skills.find(s => s.id === id)?.returns || [])))
  return parseShape(merged)
}
/** The names a LATER step may address as `{{ thisStep.<name> }}`. Item fields are
 *  deliberately absent: `{{ group.name }}` lives inside an element of `groups`, so
 *  offering it would be a binding that resolves to nothing. */
export function declaredShape(skills: Skill[], cfgSkills?: string): { lists: string[]; fields: string[] } {
  const sh = shapeOf(skills, cfgSkills)
  return {
    lists: [...(sh.container ? [sh.container] : []), ...sh.extras.map(e => e.name)],
    fields: sh.scalars.map(e => e.name),
  }
}

/** What one run of this graph will cost, in model calls.
 *
 *  On the desktop plane the model runs on a flat-rate subscription and this is only
 *  interesting; on cloud it is billed per token against the project's own key, and the
 *  seeded review went from ONE call to a panel of seven. A ten-fold cost change that a
 *  user discovers on their invoice is not a change we are allowed to make quietly.
 *
 *  Honest about what it cannot know: a repeating step's item count is decided at run time
 *  (how many groups the grouping step returns), so those steps are reported SEPARATELY as
 *  "once per <thing>" rather than folded into a single confident number. A made-up total
 *  would be worse than an incomplete one. For the same reason it is null while the skills
 *  are still loading: without their declared lists every repeating step reads as fixed.
 */
export function runCost(nodes: StageNodeT[], edges: Edge[], skills: Skill[] | null) {
  if (!skills) return null
  let fixed = 0
  const repeating: { label: string; over: string }[] = []
  nodes.forEach(n => {
    if (n.data.kind !== 'agent' && n.data.kind !== 'llm') return
    const over = (n.data.cfg?.input || '').trim()
    // A step repeats when its input names a LIST an upstream step declares. The same
    // rule the engine uses — a resolved list input runs the step once per item — so this
    // cannot drift from what actually happens.
    const target = over
      ? repeatTargetsFor(n.id, nodes, edges, skills).find(r => r.token === over)
      : undefined
    const collapses = String(n.data.cfg?.run_mode || '').toLowerCase() === 'all'
    if (target && !collapses) repeating.push({ label: n.data.label, over: target.label.split(' · ').pop() || 'item' })
    else fixed += 1
  })
  return { fixed, repeating }
}

/** The LIST fields a step's immediate predecessors hand on — what "once per …" can iterate. */
export function repeatTargetsFor(nodeId: string | undefined, nodes: StageNodeT[], edges: Edge[],
                          skills: Skill[]): RefOpt[] {
  if (!nodeId) return []
  const preds = edges.filter(e => e.target === nodeId).map(e => e.source)
  const out: RefOpt[] = []
  nodes.forEach(n => {
    if (!preds.includes(n.id)) return
    declaredShape(skills, n.data.cfg?.skills).lists.forEach(k =>
      out.push({ token: `{{ ${n.id}.${k} }}`, label: `${n.data.label} · each ${k}` }))
    if (n.data.kind === 'read') out.push({ token: `{{ ${n.id}.files }}`, label: `${n.data.label} · each file` })
  })
  return out
}

/** Links that will not resolve, checked on the canvas instead of at run time.
 *
 *  A step's IN is already checked — a binding to a field that is not there fails the node
 *  loudly. Nothing checked its OUT against what the next step needs. So the common way to
 *  break a graph was invisible until you paid for a run: wire `{{ group.groups }}`, then
 *  edit the "Group related files" skill so it no longer returns `groups`, and the wiring
 *  dangles with nothing to say so.
 *
 *  Only two checks, and both are CERTAIN — a canvas warning that is sometimes wrong is one
 *  people learn to ignore, which is worse than none:
 *
 *   1. the binding names a step that cannot reach this one (a guaranteed BindingError);
 *   2. the binding names a field of an upstream AGENT that DECLARES a shape, and the shape
 *      does not contain it. Scoped to steps that declare something on purpose: a step
 *      declaring nothing returns free text, and we cannot know what is in it.
 */
export const _REF_RE = /\{\{\s*([^}]+?)\s*\}\}/g

export function linkProblems(nodes: StageNodeT[], edges: Edge[], skills: Skill[]): Record<string, string[]> {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const label = (id: string) => byId.get(id)?.data.label || id
  const out: Record<string, string[]> = {}
  const add = (id: string, msg: string) => { (out[id] ||= []).push(msg) }

  nodes.forEach(n => {
    // every step that can reach this one, so "unknown source" means exactly that
    const inc: Record<string, string[]> = {}
    edges.forEach(e => { (inc[e.target] ||= []).push(e.source) })
    const anc = new Set<string>(); const stack = [...(inc[n.id] || [])]
    while (stack.length) { const x = stack.pop() as string; if (anc.has(x)) continue; anc.add(x); stack.push(...(inc[x] || [])) }

    Object.values(n.data.cfg ?? {}).forEach(raw => {
      for (const m of String(raw ?? '').matchAll(_REF_RE)) {
        const [root, field] = m[1].split('.')
        if (!root || root === 'trigger' || root === 'item') continue
        if (!anc.has(root)) {
          add(n.id, byId.has(root)
            ? `reads {{ ${m[1]} }}, but “${label(root)}” does not run before it — draw a link, or bind something upstream.`
            : `reads {{ ${m[1]} }}, and there is no step called “${root}”.`)
          continue
        }
        if (!field) continue
        const src = byId.get(root)
        if (!src || src.data.kind !== 'agent') continue
        const shape = declaredShape(skills, src.data.cfg?.skills)
        const declares = shape.lists.length + shape.fields.length
        if (!declares) continue          // returns free text — nothing to check against
        if (!shape.lists.includes(field) && !shape.fields.includes(field)) {
          add(n.id, `reads {{ ${m[1]} }}, but “${label(root)}” returns `
            + `${[...shape.lists.map(k => k + '[]'), ...shape.fields].join(', ')} — not ${field}.`)
        }
      }
    })
  })
  return out
}

export function upstreamRefsFor(nodeId: string | undefined, nodes: StageNodeT[], edges: Edge[],
                         skills: Skill[] = []): RefOpt[] {
  if (!nodeId) return []
  const inc: Record<string, string[]> = {}
  edges.forEach(e => { (inc[e.target] ||= []).push(e.source) })
  const anc = new Set<string>(); const st = [...(inc[nodeId] || [])]
  while (st.length) { const x = st.pop() as string; if (anc.has(x)) continue; anc.add(x); st.push(...(inc[x] || [])) }
  const refs: RefOpt[] = []
  nodes.forEach(n => {
    if (!anc.has(n.id)) return
    const fields = OUTPUT_FIELDS[n.data.kind] || []
    fields.forEach(f => refs.push({ token: `{{ ${n.id}.${f.key} }}`, label: `${n.data.label} · ${f.label}` }))
    // What this step's SKILL says it returns — otherwise a shape the product itself seeds
    // is invisible to anyone building the same graph by hand.
    const shape = declaredShape(skills, n.data.cfg?.skills)
    shape.lists.forEach(k => refs.push({ token: `{{ ${n.id}.${k} }}`, label: `${n.data.label} · ${k}` }))
    shape.fields.forEach(k => refs.push({ token: `{{ ${n.id}.${k} }}`, label: `${n.data.label} · ${k}` }))
    // a per-item classify (cfg `items` bound) exposes one readable rendering per label
    if (n.data.kind === 'llm' && n.data.cfg?.items) {
      parseList(n.data.cfg.options).forEach(o =>
        refs.push({ token: `{{ ${n.id}.groups_text.${o} }}`, label: `${n.data.label} · ${o} items` }))
    }
    // failure outputs are only bindable when the coding node routes its ✗ path
    if (n.data.kind === 'launch_run' && n.data.cfg?.on_failure === 'continue') {
      refs.push({ token: `{{ ${n.id}.error.kind }}`, label: `${n.data.label} · failure kind` })
      refs.push({ token: `{{ ${n.id}.error.message }}`, label: `${n.data.label} · failure message` })
      refs.push({ token: `{{ ${n.id}.error.node }}`, label: `${n.data.label} · failed node` })
      refs.push({ token: `{{ ${n.id}.error.ticket_id }}`, label: `${n.data.label} · failed ticket` })
    }
  })
  return refs
}

// Coerced to numbers: skill ids compare against `Skill.id` (a number), and a row seeded
// with '["25"]' would never match skill 25 — the chip rendered "Skill #25" with no name.
// Rows already stored as strings are fixed by this read, without a migration.
/** A cfg list of STRING ids (tools). `parseIds` coerces to Number, which turns every
 *  tool id into NaN and silently returns [] — a step would then look like it had no tools
 *  while its config said otherwise. */
export const parseStrings = (s?: string): string[] => {
  try { return s ? (JSON.parse(s) as unknown[]).map(String) : [] }
  catch { return [] }
}

export const parseIds = (s?: string): number[] => {
  try { return s ? (JSON.parse(s) as unknown[]).map(Number).filter(n => !Number.isNaN(n)) : [] }
  catch { return [] }
}
