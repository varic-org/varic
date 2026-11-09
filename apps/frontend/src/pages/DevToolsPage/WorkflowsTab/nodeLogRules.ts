/** The dock's rules, pure: the trace poll policy (decision 6), follow/pin, the Esc chain
 *  and the remembered height (decision 5). NodeLogDock.tsx and useNodeTrace.ts apply them.
 *  (Named `nodeLogRules`, not `nodeLogDock`: on a case-insensitive filesystem `./NodeLogDock`
 *  resolves to `nodeLogDock.ts` before `NodeLogDock.tsx`, and tsc refuses both.)
 */
import type { TraceEvent } from '../../../services/workflowTypes'

// ─── the poll ──────────────────────────────────────────────────────────────────
export const TRACE_POLL_MS = 5000

export interface Timers { setTimeout: (fn: () => void, ms: number) => unknown; clearTimeout: (id: unknown) => void }

/** Fetch a step's trace under the one rule: a closed or collapsed dock asks for NOTHING; a
 *  finished step is asked once; a live step is asked again `intervalMs` after each answer.
 *  A failed ask is retried on the same clock so the strip's "retrying" is true. Returns the
 *  stop; a result that lands after it is dropped. */
export function startTrace(o: {
  open: boolean; collapsed: boolean; live: boolean; intervalMs: number
  fetch: () => Promise<TraceEvent[]>; timers: Timers
  onEvents: (events: TraceEvent[]) => void; onError: (e: unknown) => void
}): () => void {
  if (!o.open || o.collapsed) return () => {}
  let stopped = false
  let timer: unknown = null
  const later = () => { timer = o.timers.setTimeout(tick, o.intervalMs) }
  const tick = () => {
    timer = null
    o.fetch().then(
      ev => { if (stopped) return; o.onEvents(ev); if (o.live) later() },
      e => { if (stopped) return; o.onError(e); later() },
    )
  }
  tick()
  return () => { stopped = true; if (timer != null) o.timers.clearTimeout(timer) }
}

// ─── follow / pin ──────────────────────────────────────────────────────────────
export const PIN_THRESHOLD = 40 // px from the bottom that still counts as "at the bottom"

export interface FollowState { following: boolean; newCount: number }
export type FollowAction =
  | { type: 'scroll'; fromBottom: number }
  | { type: 'arrived'; n: number }
  | { type: 'repin' }

export const FOLLOW_INITIAL: FollowState = { following: true, newCount: 0 }

export function followReduce(s: FollowState, a: FollowAction): FollowState {
  switch (a.type) {
    case 'scroll': {
      const atBottom = a.fromBottom < PIN_THRESHOLD
      if (atBottom && !s.following) return FOLLOW_INITIAL
      if (!atBottom && s.following) return { following: false, newCount: 0 }
      return s
    }
    case 'arrived':
      return s.following ? s : { ...s, newCount: s.newCount + a.n }
    case 'repin':
      return FOLLOW_INITIAL
  }
}

export const newLinesLabel = (n: number) => `↓ ${n} new line${n === 1 ? '' : 's'}`

// ─── Esc ───────────────────────────────────────────────────────────────────────
/** Expanded → collapse; collapsed → close; no dock → the run panel closes. */
export function escNext(s: { open: boolean; collapsed: boolean }): 'collapse' | 'close' | 'closeRun' {
  if (!s.open) return 'closeRun'
  return s.collapsed ? 'close' : 'collapse'
}

// ─── height ────────────────────────────────────────────────────────────────────
export const DOCK_COLLAPSED_H = 36
export const DOCK_MIN_H = 120
export const DOCK_DEFAULT_H = 260
export const DOCK_KEY_STEP = 24
const MAX_SHARE = 0.8
const LS_KEY = 'varic.nodeLogDock'

/** The floor is 120; the ceiling is 80 % of the canvas, and the floor wins over a canvas
 *  too short for it. A container of 0 is pre-layout: floor only. */
export function clampHeight(px: number, containerH: number): number {
  const floored = Math.max(px, DOCK_MIN_H)
  if (containerH <= 0) return floored
  return Math.max(DOCK_MIN_H, Math.min(floored, Math.round(containerH * MAX_SHARE)))
}

type Storage = { getItem: (k: string) => string | null; setItem: (k: string, v: string) => void }

/** One key for the user, like the chat split. Missing, malformed or refused → the default. */
export function restoreHeight(storage: Storage | undefined): number {
  try {
    const raw = storage?.getItem(LS_KEY)
    if (!raw) return DOCK_DEFAULT_H
    const p = JSON.parse(raw)
    return typeof p.h === 'number' && Number.isFinite(p.h) ? p.h : DOCK_DEFAULT_H
  } catch {
    return DOCK_DEFAULT_H
  }
}

/** Written at REST (drag end, key step), never per pointermove. */
export function saveHeight(storage: Storage | undefined, px: number): void {
  try {
    storage?.setItem(LS_KEY, JSON.stringify({ h: px }))
  } catch {
    // quota / disabled storage: the height simply is not remembered
  }
}
