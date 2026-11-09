import { createContext } from 'react'

// "add next step" from a node's + button. `opt` is the outcome label when adding
// from a specific output of a multi-output decision node.
type AddFn = (sourceId: string, screen: { x: number; y: number }, opt?: string) => void

interface AddCtxVal {
  add: AddFn
  hasOut: (id: string, handle?: string) => boolean
  dup: (id: string) => void
  del: (id: string) => void
  /** View-only canvas (the built-in Pointer): every add/dup/delete affordance is
   *  ABSENT — nodes.tsx and InsertEdge.tsx read this one flag. */
  readOnly?: boolean
}

const AddCtx = createContext<AddCtxVal>({ add: () => {}, hasOut: () => false, dup: () => {}, del: () => {} })

// ─── insertable edge: a + button between two nodes that splits the edge ───────
type InsertFn = (e: { id: string; source: string; target: string; label?: string }, screen: { x: number; y: number }) => void

const InsertCtx = createContext<InsertFn>(() => {})

// node_id -> run status, so the canvas can colour nodes after a run
const RunStatusCtx = createContext<Record<string, string>>({})

export { AddCtx, InsertCtx, RunStatusCtx }
export type { AddCtxVal, AddFn, InsertFn }
