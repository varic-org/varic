// "ADD ITS STEPS" — copying one workflow's steps into another, correctly.
//
// A REACT-FREE LEAF, and deliberately not a closure inside `builderEdits`: every answer
// here is invisible when it is wrong. A binding that was not rewritten resolves to a step
// that does not exist; a trigger binding that was not remapped points at a step that was
// dropped; an id that collided silently re-points somebody else's edges. None of that
// shows up in a screenshot, so it needs a test rather than a look.
//
// COPY, NOT REFERENCE. Reference has the better long-run property — the copy would follow
// its source — but it is a new node type in two engines plus nested runs. This copies, and
// records where each step came from, which is what makes a later re-stamp possible. It
// does NOT propagate: a stamped step does not change when its source default does.
//
// THE WORD IS "ADD ITS STEPS", NEVER "INHERIT". The user is choosing a copy, and a label
// that implied a live link would be a promise this does not keep.

import type { Edge } from '@xyflow/react'
import type { WorkflowDef, WorkflowNode } from '../../../services/workflowTypes'
import type { StageNodeT } from './workflowCanvas'
import { edge } from './builderGraph'

/** `{{ ref }}`, same shape the canvas and the engine both read. */
const REF_RE = /\{\{\s*([^}]+?)\s*\}\}/g

/** Where each stamped step came from: `<seed_key>@<content hash>`. */
export const INHERITED_FROM = 'inherited_from'

export interface StampReport {
  copied: number
  droppedTrigger: string
  rewired: number
  prefix: string
  bindings: number
  triggerBindings: number
  /** Bindings left exactly as they were because there was nothing to remap them onto. */
  unresolved: string[]
  stamp: string
}

/**
 * A content hash of the seed's steps — NOT a version number.
 *
 * The design wanted `<seed_key>@<version>`, and no seed in the repo carries a version
 * anywhere. Inventing one means a number somebody has to remember to bump, which rots on
 * the first PR that forgets, and a stamp nobody maintains answers nothing. A hash of the
 * nodes changes exactly when the steps change, needs no maintenance, and answers the only
 * question the stamp has to answer: *is this copy still the same as its source?*
 *
 * FNV-1a over canonical JSON — short, dependency-free, and stable across runs. It is not a
 * security primitive and nothing here treats it as one.
 */
export function contentHash(nodes: WorkflowNode[]): string {
  const canonical = JSON.stringify(
    nodes.map(n => [n.id, n.type, n.config ?? {}]),
    (_k, v) =>
      v && typeof v === 'object' && !Array.isArray(v)
        ? Object.keys(v as object).sort().reduce((o: Record<string, unknown>, k) => {
            o[k] = (v as Record<string, unknown>)[k]
            return o
          }, {})
        : v,
  )
  let h = 0x811c9dc5
  for (let i = 0; i < canonical.length; i++) {
    h ^= canonical.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return (h >>> 0).toString(16).padStart(8, '0')
}

/**
 * A short, predictable id prefix from a seed key — initials of its words.
 *
 * "Debug a report" → `dar_`. Short because it is read in every binding the copy carries, and
 * derived rather than chosen so two people stamping the same default get the same ids.
 * Collisions with what is already on the canvas get a counter, because an id that collides
 * silently re-points the existing node's edges — the worst failure this file can have.
 */
export function prefixFor(sourceName: string, taken: Set<string>): string {
  const initials = (sourceName || 'copy')
    .split(/[^a-z0-9]+/i)
    .filter(Boolean)
    .map(w => w[0])
    .join('')
    .toLowerCase() || 'c'
  let p = `${initials}_`
  let n = 2
  while ([...taken].some(id => id.startsWith(p))) {
    p = `${initials}${n}_`
    n += 1
  }
  return p
}

function isTrigger(n: WorkflowNode): boolean {
  return n.type === 'trigger'
}

/**
 * Rewrite every `{{ ref }}` in a cfg value.
 *
 * `rename` maps an old root to a new one. A root with no mapping is LEFT EXACTLY AS IT WAS
 * — never blanked, never dropped. That is what makes the canvas's existing "this link
 * won't resolve" badge the thing that reports it: a binding naming a step that is not
 * there fails that check loudly, whereas a silently emptied binding renders as a blank
 * field and costs a whole run to discover.
 */
function rewrite(
  value: string,
  rename: Map<string, string>,
  seen: { bindings: number; triggerBindings: number; unresolved: string[] },
  childTrigger: string,
): string {
  return value.replace(REF_RE, (whole, inner: string) => {
    const [root, ...rest] = String(inner).split('.')
    const to = rename.get(root)
    if (!to) {
      // `trigger` and `item` are the engine's own roots and belong to no step.
      if (root !== 'trigger' && root !== 'item' && root === childTrigger) {
        seen.unresolved.push(whole)
      }
      return whole
    }
    if (root === childTrigger) seen.triggerBindings += 1
    else seen.bindings += 1
    return `{{ ${[to, ...rest].join('.')} }}`
  })
}

export interface StampOptions {
  /** The step the ＋ was clicked on, if any: the copied entry steps hang off it. */
  from?: string | null
  /** The parent graph, so ids do not collide and the trigger can be found. */
  nodes: StageNodeT[]
  edges: Edge[]
}

export interface StampResult {
  nodes: StageNodeT[]
  edges: Edge[]
  report: StampReport
}

/**
 * The transform: the child's steps, minus its trigger, wired into the parent.
 *
 * - the child's TRIGGER IS DROPPED. Two triggers in one graph is two workflows, and the
 *   parent already has the one that fires.
 * - the ＋ source is wired to the trigger's SUCCESSORS, so the copied steps land where the
 *   dropped trigger's steps did rather than dangling.
 * - ids are prefixed, and every `{{ }}` that named a copied step is rewritten with them.
 * - bindings that named the CHILD'S TRIGGER are remapped onto the parent's trigger, which
 *   is a real rename (the ids differ on purpose) and is counted separately so the report
 *   can say so.
 * - every copied step records where it came from.
 */
export function stampSteps(def: WorkflowDef, opts: StampOptions): StampResult {
  const raw = (def.nodes || []).filter(n => n.type !== '_meta')
  const trigger = raw.find(isTrigger)
  const body = raw.filter(n => !isTrigger(n))
  const taken = new Set(opts.nodes.map(n => n.id))
  const prefix = prefixFor(def.name || 'copy', taken)
  // `<name>@<hash>`, NOT `<seed_key>@<hash>`. Neither plane's wire row carries `seed_key`
  // (the same fact `workflowPointer.ts` records), so the name is the only identity a
  // browser has for the source — and it is the one a reader recognises anyway. A rename
  // would make the label stale; the HASH is the half that answers the question the stamp
  // exists for, and it does not care what the workflow is called.
  const stamp = `${def.name}@${contentHash(raw)}`

  const rename = new Map<string, string>()
  body.forEach(n => rename.set(n.id, `${prefix}${n.id}`))
  const parentTrigger = opts.nodes.find(n => n.data.kind === 'trigger')
  const childTrigger = trigger?.id ?? ''
  // The remap that makes the copy work at all: the child's reply steps say
  // `{{ <its trigger>.channel }}`, and after the copy that trigger is gone.
  if (childTrigger && parentTrigger) rename.set(childTrigger, parentTrigger.id)

  const seen = { bindings: 0, triggerBindings: 0, unresolved: [] as string[] }
  const nodes: StageNodeT[] = body.map(n => {
    const c = (n.config ?? {}) as Record<string, unknown>
    const cfg = { ...((c.cfg as Record<string, string>) || {}) }
    Object.keys(cfg).forEach(k => {
      if (typeof cfg[k] === 'string') cfg[k] = rewrite(cfg[k], rename, seen, childTrigger)
    })
    // WHERE IT CAME FROM, on the node rather than in a `_meta` node. `_meta` is a reserved
    // node type all three readers filter — including the canvas loader — so a `_meta` node
    // added here would be dropped the next time the graph was loaded and saved, taking the
    // record with it. A cfg key rides with the step it describes and survives editing.
    cfg[INHERITED_FROM] = stamp
    return {
      id: `${prefix}${n.id}`,
      type: 'stage',
      position: { x: 0, y: 0 },
      data: {
        kind: n.type,
        ic: (c.ic as string) || '•',
        label: (c.label as string) ?? n.type,
        sub: (c.sub as string) || undefined,
        cfg,
      },
    } as StageNodeT
  })

  const edges: Edge[] = []
  ;(def.edges || []).forEach(e => {
    if (e.source === childTrigger) return // the dropped trigger's own edges
    const src = rename.get(e.source)
    const tgt = rename.get(e.target)
    if (!src || !tgt) return
    const ed = edge(src, tgt, e.branch || undefined)
    if (e.branch) ed.sourceHandle = e.branch
    edges.push(ed)
  })

  // The entry steps: whatever the child's trigger fed. With no trigger, whatever had no
  // predecessor inside the copied body.
  const fed = new Set(
    (def.edges || []).filter(e => e.source === childTrigger).map(e => e.target),
  )
  const entries = (
    fed.size
      ? [...fed]
      : body.filter(n => !(def.edges || []).some(e => e.target === n.id)).map(n => n.id)
  )
    .map(id => rename.get(id))
    .filter((x): x is string => Boolean(x))

  let rewired = 0
  if (opts.from) {
    entries.forEach(id => {
      edges.push(edge(opts.from as string, id))
      rewired += 1
    })
  }

  return {
    nodes,
    edges,
    report: {
      copied: nodes.length,
      droppedTrigger: (trigger?.config as { label?: string })?.label || childTrigger,
      rewired,
      prefix,
      bindings: seen.bindings,
      triggerBindings: seen.triggerBindings,
      unresolved: seen.unresolved,
      stamp,
    },
  }
}
