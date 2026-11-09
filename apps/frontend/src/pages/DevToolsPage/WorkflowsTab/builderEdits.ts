// Every edit the canvas makes to the graph: load a template, add a step (or a loop
// pair), patch a node's config, delete one, tidy the layout.
//
// A factory, not a hook — it declares none, so calling it where the component used to
// declare these closures leaves the hook order untouched. Each closure captures the
// same `nodes`/`edges` the inline version did, from the same render.

import type { Dispatch, SetStateAction } from 'react'
import type { Edge } from '@xyflow/react'
import type { HarnessModel } from '../../../services/devtoolsService'
import type { StageNodeT } from './workflowCanvas'
import { PRESETS, parseList, nodeHeight, edgeBranch } from './workflowCanvas'
import { layout, COL, freeSpot, makeRoom } from './workflowGeometry'
import { agentPrefillFor } from './agentPrefill'
import { buildTemplate, edge, mkNode, presetNode } from './builderGraph'
import { modelLabel } from './inspectorMeta'
import { stampSteps } from './stampSteps'
import type { StampReport } from './stampSteps'
import type { WorkflowDef } from '../../../services/workflowTypes'

interface EditDeps {
  nodes: StageNodeT[]
  edges: Edge[]
  setNodes: Dispatch<SetStateAction<StageNodeT[]>>
  setEdges: Dispatch<SetStateAction<Edge[]>>
  setSelId: Dispatch<SetStateAction<string | null>>
  setTmpl: Dispatch<SetStateAction<string>>
  setPal: Dispatch<SetStateAction<{ x: number; y: number } | null>>
  pendingEdge: { id: string; source: string; target: string; label?: string } | null
  setPendingEdge: Dispatch<SetStateAction<{ id: string; source: string; target: string; label?: string } | null>>
  pendingFrom: { source: string; opt?: string } | null
  setPendingFrom: Dispatch<SetStateAction<{ source: string; opt?: string } | null>>
  models: HarnessModel[]
  agentPrefill: { base: string; review: string }
  onStamped?: (report: StampReport) => void
}

function graphEdits({
  nodes, edges, setNodes, setEdges, setSelId, setTmpl, setPal, pendingEdge,
  setPendingEdge, pendingFrom, setPendingFrom, models, agentPrefill, onStamped,
}: EditDeps) {
  // "ADD ITS STEPS" — one default's steps copied into this graph. The transform is a
  // React-free leaf (`stampSteps`) because every answer in it is invisible when wrong;
  // this closure is only the canvas half: place the copies, wire them, say what happened.
  //
  // The copies land through `layout()` rather than beside the ＋ source: five steps
  // arriving one column apart would overlap whatever is already there, and a re-layout is
  // what the canvas already does for a definition whose nodes have no positions.
  const stampDefault = (def: WorkflowDef) => {
    const from = pendingFrom?.source ?? pendingEdge?.source ?? null
    const got = stampSteps(def, { from, nodes, edges })
    if (!got.nodes.length) return
    const nextEdges = edges.concat(got.edges)
    setEdges(nextEdges)
    setNodes(layout(nodes.concat(got.nodes), nextEdges))
    setSelId(got.nodes[0].id)
    closePal()
    onStamped?.(got.report)
  }
  const loadTemplate = (which: string) => {
    if (!which) return
    setTmpl(which)
    const t = buildTemplate(which)
    // Templates land whole (they never go through addStep), so their agent nodes get
    // the same pre-fill — a canvas you can't save is not a starting point.
    t.nodes.forEach(n => prefillAgent(n, t.nodes, t.edges))
    setNodes(t.nodes); setEdges(t.edges); setSelId(null); setPal(null)
  }
  const closePal = () => { setPal(null); setPendingEdge(null); setPendingFrom(null) }

  // a loop is a PAIR: For-each → End-loop. Steps inserted on the edge between them
  // become the per-row body; steps after End-loop run once.
  const addLoopPair = () => {
    const start = mkNode('loop', '⟲', 'For each', 'one run per row')
    const end = mkNode('loop_end', '⊟', 'End loop')
    start.data.cfg = { end: end.id }
    end.data.cfg = { start: start.id }
    const internal = edge(start.id, end.id)
    let newEdges: Edge[]
    let base = nodes
    if (pendingEdge) {
      const into = edge(pendingEdge.source, start.id, pendingEdge.label)
      if (pendingEdge.label) into.sourceHandle = pendingEdge.label
      newEdges = edges.filter(ed => ed.id !== pendingEdge.id).concat([into, internal, edge(end.id, pendingEdge.target)])
      // a loop is TWO steps, so it needs two columns of room, not one
      base = makeRoom(nodes, pendingEdge.source, pendingEdge.target, newEdges, 3)
      start.position = placeAfter(base, pendingEdge.source, pendingEdge.target, start)
      end.position = placeAfter([...base, start], start.id, pendingEdge.target, end)
    } else if (pendingFrom) {
      const into = edge(pendingFrom.source, start.id, pendingFrom.opt)
      if (pendingFrom.opt) into.sourceHandle = pendingFrom.opt
      newEdges = edges.concat([into, internal])
      start.position = placeAfter(nodes, pendingFrom.source, undefined, start)
      end.position = placeAfter([...nodes, start], start.id, undefined, end)
    } else {
      const maxX = nodes.reduce((m, nd) => Math.max(m, nd.position.x), 0)
      start.position = { x: nodes.length ? maxX + COL : 80, y: 120 }
      end.position = { x: start.position.x + COL, y: 120 }
      newEdges = edges.concat(internal)
    }
    setEdges(newEdges)
    setNodes([...base, start, end])
    setSelId(start.id); closePal()
  }

  // Fill a freshly added agent node's required model before it lands on the canvas,
  // so a node the user never opens is still saveable. Mutates the not-yet-committed
  // node; the label mirrors what apply() writes so the two can't read differently.
  const prefillAgent = (n: StageNodeT, allNodes: StageNodeT[], allEdges: Edge[]) => {
    if (n.data.kind !== 'agent') return
    const id = agentPrefillFor(n.id, allNodes, allEdges, agentPrefill)
    if (!id) return   // registry unreachable — the Inspector still fills it on open
    n.data.cfg = { ...(n.data.cfg ?? {}), model: id }
    if (models.length) n.data.sub = `agent · ${modelLabel(models, id)}`
  }

  // One column right of `srcId`, vertically between it and `tgtId` when there is one,
  // then nudged down until the slot is actually free.
  const placeAfter = (all: StageNodeT[], srcId: string, tgtId: string | undefined, n: StageNodeT) => {
    const s = all.find(x => x.id === srcId)
    if (!s) return { x: 80, y: 120 }
    const t = tgtId ? all.find(x => x.id === tgtId) : undefined
    const y = t ? Math.round((s.position.y + t.position.y) / 2) : s.position.y
    return freeSpot(all, s.position.x + COL, y, nodeHeight(n.data))
  }
  const addStep = (key: string) => {
    if (PRESETS[key]?.t === 'loop') { addLoopPair(); return }
    const n = presetNode(key)
    if (pendingEdge) {
      // insert on a link: split source→target into source→new→target, sliding only
      // what follows so the new step has somewhere to sit
      const split = edge(pendingEdge.source, n.id, pendingEdge.label)
      if (pendingEdge.label) split.sourceHandle = pendingEdge.label
      const newEdges = edges.filter(ed => ed.id !== pendingEdge.id)
        .concat([split, edge(n.id, pendingEdge.target)])
      const base = makeRoom(nodes, pendingEdge.source, pendingEdge.target, newEdges, 2)
      n.position = placeAfter(base, pendingEdge.source, pendingEdge.target, n)
      prefillAgent(n, [...base, n], newEdges)
      setEdges(newEdges)
      setNodes([...base, n])
    } else if (pendingFrom) {
      // add a next step from a node's + button (optionally a specific decision
      // outcome) — one column to its right, nudged clear of anything already there
      const e = edge(pendingFrom.source, n.id, pendingFrom.opt)
      if (pendingFrom.opt) e.sourceHandle = pendingFrom.opt
      const newEdges = edges.concat(e)
      n.position = placeAfter(nodes, pendingFrom.source, undefined, n)
      prefillAgent(n, [...nodes, n], newEdges)
      setEdges(newEdges)
      setNodes([...nodes, n])
    } else {
      // free, unconnected node — drop it to the right, keep manual layout
      const maxX = nodes.reduce((m, nd) => Math.max(m, nd.position.x), 0)
      n.position = { x: nodes.length ? maxX + 210 : 80, y: 120 }
      prefillAgent(n, [...nodes, n], edges)
      setNodes(ns => [...ns, n])
    }
    setSelId(n.id); closePal()
  }

  const applyPatch = (id: string, patch: { label?: string; sub?: string; cfg?: Record<string, string> }) => {
    // reconcile decision branches when a classify node's outcomes change:
    // rename one (1 removed + 1 added) → remap its edge; delete one → drop its edge.
    if (patch.cfg && 'options' in patch.cfg) {
      const node = nodes.find(n => n.id === id)
      if (node?.data.kind === 'llm') {
        const before = parseList(node.data.cfg?.options)
        const after = parseList(patch.cfg.options)
        const removed = before.filter(o => !after.includes(o))
        const added = after.filter(o => !before.includes(o))
        if (removed.length) {
          setEdges(es =>
            (removed.length === 1 && added.length === 1)
              ? es.map(e => (e.source === id && edgeBranch(e) === removed[0]) ? { ...e, label: added[0], sourceHandle: added[0] } : e)
              : es.filter(e => !(e.source === id && removed.includes(edgeBranch(e) ?? ''))))
        }
      }
    }
    // reconcile the coding node's ✗ port: turning continue-on-failure ON brands the
    // existing plain outgoing edge as the ✓ branch; turning it OFF drops the failure
    // branch and un-brands ✓ (so the node goes back to a single output).
    if (patch.cfg && 'on_failure' in patch.cfg && nodes.find(n => n.id === id)?.data.kind === 'launch_run') {
      if (patch.cfg.on_failure === 'continue') {
        setEdges(es => es.map(e => e.source === id && edgeBranch(e) === undefined ? { ...e, label: '✓', sourceHandle: '✓' } : e))
      } else {
        setEdges(es => es
          .filter(e => !(e.source === id && edgeBranch(e) === 'failure'))
          .map(e => e.source === id && edgeBranch(e) === '✓' ? { ...e, label: undefined, sourceHandle: undefined } : e))
      }
    }
    setNodes(ns => ns.map(n => n.id === id ? { ...n, data: { ...n.data, ...(patch.label !== undefined ? { label: patch.label } : {}), ...(patch.sub !== undefined ? { sub: patch.sub } : {}), ...(patch.cfg !== undefined ? { cfg: patch.cfg } : {}) } } : n))
  }
  const del = (id: string) => {
    const node = nodes.find(n => n.id === id)
    // deleting either half of a loop removes the whole loop (start + end + body),
    // bridging the loop's predecessors straight to the end's successors.
    if (node && (node.data.kind === 'loop' || node.data.kind === 'loop_end')) {
      const startId = node.data.kind === 'loop' ? id : (node.data.cfg?.start as string | undefined)
      const start = nodes.find(n => n.id === startId)
      const endId = start?.data.cfg?.end as string | undefined
      if (startId && endId) {
        const out: Record<string, string[]> = {}, inc: Record<string, string[]> = {}
        edges.forEach(e => { (out[e.source] ||= []).push(e.target); (inc[e.target] ||= []).push(e.source) })
        const reach = (s: string, adj: Record<string, string[]>) => {
          const seen = new Set<string>(); const st = [...(adj[s] || [])]
          while (st.length) { const x = st.pop() as string; if (seen.has(x)) continue; seen.add(x); st.push(...(adj[x] || [])) }
          return seen
        }
        const body = new Set([...reach(startId, out)].filter(x => reach(endId, inc).has(x)))
        const remove = new Set([startId, endId, ...body])
        const bridges: Edge[] = []
        edges.filter(e => e.target === startId).forEach(p => edges.filter(e => e.source === endId).forEach(s => {
          if (p.source === s.target) return
          const b = edge(p.source, s.target, p.label as string | undefined)
          if (p.sourceHandle) b.sourceHandle = p.sourceHandle
          bridges.push(b)
        }))
        setNodes(ns => ns.filter(n => !remove.has(n.id)))
        setEdges(es => es.filter(e => !remove.has(e.source) && !remove.has(e.target)).concat(bridges))
        setSelId(null)
        return
      }
    }
    // bridge the gap: reconnect each incoming source to each outgoing target so a
    // deleted middle node doesn't break the chain. Carry the incoming edge's
    // branch label/handle so decision routing survives.
    const incoming = edges.filter(e => e.target === id)
    const outgoing = edges.filter(e => e.source === id)
    const bridges: Edge[] = []
    incoming.forEach(inc => outgoing.forEach(out => {
      if (inc.source === out.target) return  // no self-loop
      const b = edge(inc.source, out.target, inc.label as string | undefined)
      if (inc.sourceHandle) b.sourceHandle = inc.sourceHandle
      bridges.push(b)
    }))
    setNodes(ns => ns.filter(n => n.id !== id))
    setEdges(es => es.filter(e => e.source !== id && e.target !== id).concat(bridges))
    setSelId(null)
  }
  const tidy = () => setNodes(ns => layout(ns, edges))

  return {
    stampDefault, addStep, applyPatch, closePal, del, loadTemplate, tidy }
}

export { graphEdits }
