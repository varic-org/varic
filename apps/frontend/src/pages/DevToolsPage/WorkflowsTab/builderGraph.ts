// Ids, node/edge factories, the starter templates and the flow ⇄ stored-definition
// mapping.
//
// SEQ and EID are module-level counters that this file RESETS and INCREMENTS, and an
// ES module cannot assign to an imported binding — so every function that writes one
// has to live here. That is why `duplicate` and `onConnect` came along out of the
// component: both mint an edge id with `++EID`, and neither could have stayed behind
// once the counters moved. Everything that merely CALLS edge()/nid() is free to live
// in a sibling.

import { useCallback } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { addEdge } from '@xyflow/react'
import type { Connection, Edge } from '@xyflow/react'
import type { Connection as Conn } from '../../../services/connectionService'
import type { WorkflowDef, WorkflowNode, WorkflowEdge } from '../../../services/workflowService'
import type { NType, StageNodeT } from './workflowCanvas'
import { PRESETS, KIND_ICON, nodeHeight } from './workflowCanvas'
import { layout, GAP, freeSpot } from './workflowGeometry'
import { withoutClosed } from './limited'

// ─── ids + node builders ──────────────────────────────────────────────────────
let SEQ = 0

const nid = () => `n${++SEQ}`

const mkNode = (kind: NType, ic: string, label: string, sub?: string, cfg: Record<string, string> = {}): StageNodeT =>
  ({ id: nid(), type: 'stage', position: { x: 0, y: 0 }, data: { kind, ic, label, sub, cfg } })

const presetNode = (key: string) => { const p = PRESETS[key]; return mkNode(p.t, p.ic, p.label, p.sub, { ...p.cfg }) }

// A template step that reuses a generic preset under a journey-specific name. The agent
// preset carries no cfg, so the node built here is IDENTICAL to the plain preset — only
// the words on the card change.
const namedNode = (key: string, label: string, sub?: string) => {
  const n = presetNode(key)
  n.data.label = label
  if (sub !== undefined) n.data.sub = sub
  return n
}

const triggerNode = (label: string, sub: string) => mkNode('trigger', '⏰', label, sub)

let EID = 0

const edge = (s: string, t: string, label?: string): Edge => ({ id: `e${++EID}`, source: s, target: t, label, type: 'insertable' })

// ─── templates (flat graphs, auto-laid-out) ───────────────────────────────────
function buildTemplate(which: string): { nodes: StageNodeT[]; edges: Edge[] } {
  SEQ = 0
  const N: StageNodeT[] = []
  const E: Edge[] = []
  const add = (n: StageNodeT) => { N.push(n); return n.id }
  const chain = (...ids: string[]) => { for (let i = 1; i < ids.length; i++) E.push(edge(ids[i - 1], ids[i])) }

  if (which === 'blank') {
    add(triggerNode('Pick a trigger', '— configure —'))
  } else if (which === 'pr') {
    // The trigger KEY is set, not just its subtitle: the backend matches a webhook by
    // `config.cfg.trigger`, so a trigger carrying only the subtitle would never fire.
    const prTrig = triggerNode('When a PR is opened', 'GitHub · pr.opened')
    prTrig.data.cfg = { trigger: 'pr.opened' }
    const t = add(prTrig)
    chain(t, add(presetNode('prdiff')), add(namedNode('agent', 'Review the diff', 'agent · profile + model')), add(presetNode('gate')), add(presetNode('postcomment')))
  }
  return { nodes: layout(N, E), edges: E }
}

// ─── persistence: flow ⇄ backend definition ───────────────────────────────────
// The one canvas-node → stored-node mapping. `workflowNeedsPr` reads a saved
// definition's shape, so the builder has to speak that shape too — a second,
// slightly-different mapping is how the two ▶ Run buttons would start disagreeing
// about whether a workflow needs a PR.
const toWfNode = (n: StageNodeT): WorkflowNode => ({
  id: n.id, type: n.data.kind,
  config: { label: n.data.label, sub: n.data.sub ?? '', ic: n.data.ic, cfg: n.data.cfg ?? {} },
  position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
})

// `state` is an object, not a positional boolean, on purpose: as a bare third
// argument it read as "is this a draft?" at the call site and ▶ Run passed
// `false`, silently DEACTIVATING the workflow it was running (an active PR-webhook
// workflow stopped firing because someone pressed ▶). Naming it makes the wrong
// value unwritable by accident.
function flowToPayload(projectId: number, name: string, state: { active: boolean }, nodes: StageNodeT[], edges: Edge[]) {
  const outNodes: WorkflowNode[] = nodes.map(toWfNode)
  const outEdges: WorkflowEdge[] = edges.map(e => ({ source: e.source, target: e.target, branch: (e.label as string) || null }))
  return { project_id: projectId, name: name.trim() || 'Untitled workflow', nodes: outNodes, edges: outEdges, is_active: state.active }
}

function flowFromDef(def: WorkflowDef): { nodes: StageNodeT[]; edges: Edge[] } {
  const raw = def.nodes.filter(n => n.type !== '_meta')
  // advance the id counter past every loaded id so newly-added nodes never reuse
  // an existing id (a collision silently re-points edges and drops the old node)
  SEQ = raw.reduce((m, n) => { const x = /^n(\d+)$/.exec(n.id); return x ? Math.max(m, parseInt(x[1], 10)) : m }, 0)
  const nodes: StageNodeT[] = raw.map(n => {
    const c = (n.config ?? {}) as Record<string, unknown>
    const kind = n.type as NType
    return {
      id: n.id, type: 'stage',
      position: n.position ? { x: n.position.x, y: n.position.y } : { x: 0, y: 0 },
      data: {
        kind,
        ic: (c.ic as string) || KIND_ICON[kind] || '•',
        label: (c.label as string) ?? n.type,
        sub: (c.sub as string) || undefined,
        cfg: (c.cfg as Record<string, string>) || {},
      },
    }
  })
  const edges: Edge[] = def.edges.map(e => {
    const ed = edge(e.source, e.target, e.branch || undefined)
    if (e.branch) ed.sourceHandle = e.branch
    return ed
  })
  const needsLayout = nodes.every(n => n.position.x === 0 && n.position.y === 0)
  return { nodes: needsLayout ? layout(nodes, edges) : nodes, edges }
}

// The two counter writes that used to sit inside WorkflowBuilder. A hook, so it
// occupies exactly the one useCallback slot the inline version did.
function useOnConnect(setEdges: Dispatch<SetStateAction<Edge[]>>) {
  const onConnect = useCallback((c: Connection) => setEdges(es => addEdge({ ...c, id: `e${++EID}`, type: 'insertable', label: c.sourceHandle || undefined }, es)), [setEdges])
  return onConnect
}

  // A parallel copy: same step, same inputs, same outputs — which is exactly what a
  // fourth review lens is. Placed directly under the original, nudged clear like any
  // other add, so duplicating never re-arranges the graph either (R164).
function duplicateNode({ nodes, edges, connections, setNodes, setEdges, setSelId }: {
  nodes: StageNodeT[]
  /** The copy leaves behind any connection this person may not use. */
  connections: Conn[]
  edges: Edge[]
  setNodes: Dispatch<SetStateAction<StageNodeT[]>>
  setEdges: Dispatch<SetStateAction<Edge[]>>
  setSelId: Dispatch<SetStateAction<string | null>>
}) {
  const duplicate = (id: string) => {
    const src = nodes.find(n => n.id === id)
    if (!src) return
    const copy: StageNodeT = {
      ...src, id: nid(), selected: false,
      data: { ...src.data, cfg: withoutClosed(connections, src.data.cfg ?? {}) },
      position: freeSpot(nodes, src.position.x, src.position.y + nodeHeight(src.data) + GAP, nodeHeight(src.data)),
    }
    const cloned = edges.flatMap(e => {
      if (e.source === id && e.target === id) return []          // a self-link cannot exist (R162)
      if (e.target === id) return [{ ...e, id: `e${++EID}`, target: copy.id }]
      if (e.source === id) return [{ ...e, id: `e${++EID}`, source: copy.id }]
      return []
    })
    setEdges(es => es.concat(cloned))
    setNodes(ns => [...ns, copy])
    setSelId(copy.id)
  }
  return duplicate
}

export {
  EID, SEQ, buildTemplate, duplicateNode, edge, flowFromDef, flowToPayload, mkNode,
  namedNode, nid, presetNode, toWfNode, triggerNode, useOnConnect,
}
