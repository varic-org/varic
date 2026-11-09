/** Where a step SITS. Auto-layout, the loop bands drawn behind a for-each body,
 *  placing one new step without disturbing the rest, and the back-edge detour.
 *  Pure geometry — no React, no service calls.
 */
import dagre from 'dagre'
import type { Node, Edge } from '@xyflow/react'
import type { StageNodeT } from './workflowCanvas'
import { nodeHeight, nodeOutcomes, edgeBranch } from './workflowCanvas'

// one band per loop, wrapping ONLY the body (the steps between For-each and
// End-loop). The For-each and End-loop nodes sit OUTSIDE the band, on each side.
export function loopBands(nodes: StageNodeT[], edges: Edge[]): Node[] {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const out: Record<string, string[]> = {}, inc: Record<string, string[]> = {}
  edges.forEach(e => { (out[e.source] ||= []).push(e.target); (inc[e.target] ||= []).push(e.source) })
  const reach = (s: string, adj: Record<string, string[]>) => {
    const seen = new Set<string>(); const st = [...(adj[s] || [])]
    while (st.length) { const x = st.pop() as string; if (seen.has(x)) continue; seen.add(x); st.push(...(adj[x] || [])) }
    return seen
  }
  const bands: Node[] = []
  nodes.forEach(n => {
    if (n.data.kind !== 'loop') return
    const endId = n.data.cfg?.end as string | undefined
    const end = endId ? byId.get(endId) : undefined
    if (!end || !endId) return
    const bodyAnc = reach(endId, inc)
    const body = [...reach(n.id, out)].filter(x => bodyAnc.has(x)).map(id => byId.get(id)).filter((m): m is StageNodeT => !!m)
    const pad = 16
    let x, y, w, h
    if (body.length) {
      const minX = Math.min(...body.map(m => m.position.x)), minY = Math.min(...body.map(m => m.position.y))
      const maxX = Math.max(...body.map(m => m.position.x + 180)), maxY = Math.max(...body.map(m => m.position.y + nodeHeight(m.data)))
      x = minX - pad; y = minY - pad - 8; w = (maxX - minX) + pad * 2; h = (maxY - minY) + pad * 2 + 8
    } else {
      // empty loop: placeholder box in the gap between For-each and End-loop
      const left = n.position.x + 180, right = end.position.x
      const mid = (left + right) / 2, halfW = Math.max((right - left) / 2 - 6, 52)
      x = mid - halfW; y = n.position.y - pad - 8; w = halfW * 2; h = nodeHeight(n.data) + pad * 2 + 8
    }
    bands.push({
      id: `band-${n.id}`, type: 'loopband', draggable: false, selectable: false, zIndex: -1,
      position: { x, y }, data: { w, h, empty: body.length === 0 },
    })
  })
  return bands
}

// ─── dagre auto-layout (tidy a graph left→right) ──────────────────────────────
export function layout(nodes: StageNodeT[], edges: Edge[]): StageNodeT[] {
  const g = new dagre.graphlib.Graph()
  g.setGraph({ rankdir: 'LR', nodesep: 30, ranksep: 70 })
  g.setDefaultEdgeLabel(() => ({}))
  nodes.forEach(n => g.setNode(n.id, { width: 176, height: nodeHeight(n.data) }))
  edges.forEach(e => g.setEdge(e.source, e.target))
  dagre.layout(g)
  const positioned = nodes.map(n => {
    const p = g.node(n.id)
    return { ...n, position: { x: p.x - 88, y: p.y - nodeHeight(n.data) / 2 } }
  })
  return enforceOutcomeOrder(positioned, edges)
}

// ─── placing ONE new step without disturbing the others ───────────────────────
// Adding a step used to re-run the dagre layout over the whole graph, so every node
// jumped. Re-arranging is ⤧ Tidy's job and the user's call. These place the new step
// where it belongs and nudge it DOWN into free space instead — which is also what
// makes a fan-out read correctly: the second branch off a step stacks under the first.
export const COL = 210, NODE_W = 176, GAP = 26
export const collides = (nodes: StageNodeT[], x: number, y: number, h: number) =>
  nodes.some(n => Math.abs(n.position.x - x) < NODE_W - 8
    && y < n.position.y + nodeHeight(n.data) + GAP && n.position.y < y + h + GAP)
export const freeSpot = (nodes: StageNodeT[], x: number, y: number, h: number) => {
  let out = y                                  // 16 = the canvas snap grid
  for (let i = 0; i < 80 && collides(nodes, x, out, h); i++) out += 16
  return { x, y: out }
}
export const downstreamOf = (start: string, edges: Edge[]): Set<string> => {
  const seen = new Set<string>(); const q = [start]
  while (q.length) {
    const x = q.shift() as string
    if (seen.has(x)) continue                  // a back-link must not loop forever
    seen.add(x)
    edges.filter(e => e.source === x).forEach(e => q.push(e.target))
  }
  return seen
}
// Inserting ON a link needs room between two steps that are already adjacent. Only
// what follows the insertion point slides, and only as far as the gap is short —
// nothing upstream or on a parallel branch moves at all.
export function makeRoom(nodes: StageNodeT[], srcId: string, tgtId: string, edges: Edge[], cols: number) {
  const s = nodes.find(n => n.id === srcId), t = nodes.find(n => n.id === tgtId)
  if (!s || !t) return nodes
  const need = COL * cols - (t.position.x - s.position.x)
  if (need <= 0) return nodes
  const dx = Math.ceil(need / 16) * 16
  const moving = downstreamOf(tgtId, edges)
  moving.delete(srcId)                         // a cycle must not drag the source along
  return nodes.map(n => moving.has(n.id)
    ? { ...n, position: { ...n.position, x: n.position.x + dx } } : n)
}

// dagre doesn't know a decision node's outputs have a fixed top→bottom order
// (critical above major …), so its children can end up reversed → crossed edges.
// Re-stack each decision node's children (and their subtrees) to match the
// outcome order, top to bottom.
export function enforceOutcomeOrder(nodes: StageNodeT[], edges: Edge[]): StageNodeT[] {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const subtree = (root: string, stop: string): Set<string> => {
    const seen = new Set<string>(); const q = [root]
    while (q.length) {
      const x = q.shift() as string
      if (seen.has(x) || x === stop) continue
      seen.add(x)
      edges.filter(e => e.source === x).forEach(e => q.push(e.target))
    }
    return seen
  }
  nodes.forEach(n => {
    const outs = nodeOutcomes(n.data)
    if (outs.length < 2) return
    const seen = new Set<string>()
    const children = outs
      .map(o => edges.find(e => e.source === n.id && edgeBranch(e) === o)?.target)
      .map(t => (t ? byId.get(t) : undefined))
      // several outcomes can converge on ONE node (the fix template's three
      // severity lanes) — reorder each distinct child once, not per edge
      .filter((c): c is StageNodeT => !!c && !seen.has(c.id) && (seen.add(c.id), true))
    if (children.length < 2) return
    // reassign the children's vertical slots in outcome order (top → bottom),
    // shifting each child's whole subtree by the same delta
    const slots = children.map(c => c.position.y).sort((a, b) => a - b)
    children.forEach((child, i) => {
      const delta = slots[i] - child.position.y
      if (!delta) return
      subtree(child.id, n.id).forEach(sid => {
        const nd = byId.get(sid)
        if (nd) nd.position = { ...nd.position, y: nd.position.y + delta }
      })
    })
  })
  return nodes
}

// A link that runs BACKWARDS (its target sits left of its source) gets a deliberate
// dip under the graph instead of a bezier between two left/right handles — that one
// comes out almost flat and hides behind the row of steps it crosses, which is how a
// back-link ended up looking like a second copy of a forward one. Control points below
// both ends make the detour unmistakable and land it in the target's left handle
// travelling the right way. Returned with the midpoint so the ＋ rides the dip.
export function backEdgePath(sx: number, sy: number, tx: number, ty: number): [string, number, number] {
  const span = sx - tx
  const dip = Math.max(sy, ty) + Math.max(150, Math.min(280, 120 + span * 0.09))
  const out = Math.max(90, Math.min(220, span * 0.22))
  return [`M ${sx},${sy} C ${sx + out},${dip} ${tx - out},${dip} ${tx},${ty}`,
          (sx + tx) / 2, (sy + ty + 6 * dip) / 8]
}
