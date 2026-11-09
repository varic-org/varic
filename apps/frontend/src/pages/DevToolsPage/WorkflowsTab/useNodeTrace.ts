import { useEffect, useState } from 'react'
import { workflowService } from '../../../services/workflowService'
import type { TraceEvent } from '../../../services/workflowTypes'
import { TRACE_POLL_MS, startTrace } from './nodeLogRules'

export interface TraceState { events: TraceEvent[]; loading: boolean; error: boolean }

const timers = {
  setTimeout: (fn: () => void, ms: number) => window.setTimeout(fn, ms),
  clearTimeout: (id: unknown) => window.clearTimeout(id as number),
}

/** One step's trace under decision 6: nothing while `open` is false, once for a finished
 *  step, every 5 s while `live`. Never throws — a failed fetch sets `error` and keeps the
 *  rows already shown; the policy itself is `startTrace` (nodeLogRules.ts), tested there. */
export function useNodeTrace(
  runId: number, nodeId: string | null,
  o: { open: boolean; live: boolean; projectId: number },
): TraceState {
  const [state, setState] = useState<TraceState>({ events: [], loading: true, error: false })
  // A new step: the last step's rows must not sit under this one's header.
  useEffect(() => { setState({ events: [], loading: true, error: false }) }, [runId, nodeId])
  useEffect(() => {
    if (nodeId == null) return
    return startTrace({
      open: o.open, collapsed: false, live: o.live, intervalMs: TRACE_POLL_MS, timers,
      fetch: () => workflowService.getRunTrace(runId, nodeId, o.projectId),
      onEvents: events => setState({ events, loading: false, error: false }),
      onError: () => setState(s => ({ ...s, loading: false, error: true })),
    })
  }, [runId, nodeId, o.projectId, o.open, o.live])
  return state
}
