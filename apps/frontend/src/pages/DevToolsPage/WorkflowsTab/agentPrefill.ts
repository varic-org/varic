import type { Edge } from '@xyflow/react'
import type { StageNodeT } from './workflowCanvas'

// ─── the agent node's pre-filled model ────────────────────────────────────────
// The model is REQUIRED, so a new node must never arrive with the field blank —
// "required" is satisfied by default, not by making the user fight an empty picker.
// WHICH default mirrors the engines' own rule: both derive `reviewing` from whether
// a PR diff reached the step, so the builder asks the same question statically —
// is anything upstream reading pr.diff? A review step pre-fills the flagship; every
// other agent step pre-fills the cheap classifier default, exactly as at run time.
type AgentPrefill = { base: string; review: string }

const nodeReadsDiff = (n: StageNodeT): boolean =>
  (n.data.cfg?.capability ?? '') === 'pr.diff' || (n.data.sub ?? '').includes('pr.diff')

function agentPrefillFor(nodeId: string, nodes: StageNodeT[], edges: Edge[], p: AgentPrefill): string {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const seen = new Set<string>([nodeId])
  const stack = edges.filter(e => e.target === nodeId).map(e => e.source)
  while (stack.length) {
    const id = stack.pop() as string
    if (seen.has(id)) continue          // cycles + diamonds: visit each ancestor once
    seen.add(id)
    const n = byId.get(id)
    if (n && nodeReadsDiff(n)) return p.review || p.base
    edges.filter(e => e.target === id).forEach(e => stack.push(e.source))
  }
  return p.base || p.review
}

export { agentPrefillFor, nodeReadsDiff }
export type { AgentPrefill }
