// Test server's live state, shared by My model's forms and the create wizard's My
// model: start a run, POLL it until it ends (`GET …/checks/{run}/?after=N` every ~1.5 s, the
// same on both planes), stop it.
//
// A RUN NOBODY IS WATCHING IS STOPPED: leaving the form, Cancel, an address/key/model edit
// and `clear()` all cancel it on the server, so a forgotten tab never holds a worker for
// twenty minutes. Stop is acknowledged at once ("Stopping…") and the poll carries on until
// the server says the run has ended. All of that holds WHILE THE START IS IN FLIGHT too
// (`startGate`): a run id that lands after Cancel/close/edit is cancelled unseen, and one
// that lands after Stop is followed and stopped.
import { useCallback, useEffect, useRef, useState } from 'react'
import { endpointService } from '../../../services/endpointService'
import type { EndpointScope } from '../../../services/endpointService'
import type { CheckInfo, CheckRun, EndpointIn } from '../../../services/endpointTypes'
import { extractError } from '../../../utils/apiError'
import { isActive, lastSeq, mergeRun, startGate } from './endpointChecks'

export const POLL_MS = 1500

export interface EndpointChecks {
  run: CheckRun | null
  catalog: CheckInfo[]
  total: number
  /** What the current run tested — a save sends exactly this. */
  tested: EndpointIn | null
  startedAt: number | null
  endedAt: number | null
  error: string | null
  running: boolean
  /** Stop was pressed and the server has not said the run ended yet. */
  stopping: boolean
  /** `stored`: test the project's saved connection (no key in the payload). */
  start: (scope: EndpointScope | null, payload: EndpointIn, opts?: { stored?: boolean }) => void
  stop: () => void
  clear: () => void
}

const queued = (runId: string, model: string): CheckRun => ({
  run_id: runId, state: 'queued', seq: 0, tested_model: '', requested_model: model,
  rows: [], error: '', verdict: '', blocking: [], unfinished: [], unconfirmed: [], warnings: [], models: [],
  embedding_models: [], needs_model: false, requests: 0, min_window: 0, wire: '', queued_s: 0, note: '', http_note: '',
})

export function useEndpointChecks(): EndpointChecks {
  const [run, setRun] = useState<CheckRun | null>(null)
  const [catalog, setCatalog] = useState<CheckInfo[]>([])
  const [tested, setTested] = useState<EndpointIn | null>(null)
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const [endedAt, setEndedAt] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [stopping, setStopping] = useState(false)
  // The run being followed, and how to stop following it — refs, so unmount sees them.
  const live = useRef<{ runId: string; halt: () => void } | null>(null)
  const [gate] = useState(startGate)

  const abandon = useCallback(() => {
    gate.drop()
    const following = live.current
    live.current = null
    if (!following) return
    following.halt()
    endpointService.cancelChecks(following.runId).catch(() => {})
  }, [gate])

  useEffect(() => {
    endpointService.checksCatalog().then(setCatalog).catch(() => setCatalog([]))
    return abandon
  }, [abandon])

  const follow = useCallback((first: CheckRun) => {
    let current = first
    let timer: ReturnType<typeof setTimeout> | undefined
    let halted = false
    const poll = () => endpointService.checks(current.run_id, lastSeq(current.rows))
      .then(page => {
        if (halted) return
        current = mergeRun(current, page)
        setRun(current)
        if (isActive(current)) timer = setTimeout(poll, POLL_MS)
        else { live.current = null; setEndedAt(Date.now()); setStopping(false) }
      })
      .catch(() => { if (!halted) timer = setTimeout(poll, POLL_MS * 2) })
    live.current = { runId: first.run_id, halt: () => { halted = true; if (timer) clearTimeout(timer) } }
    timer = setTimeout(poll, POLL_MS)
  }, [])

  const clear = useCallback(() => {
    abandon()
    setRun(null); setTested(null); setError(null); setStartedAt(null)
    setEndedAt(null); setStopping(false); setPending(false)
  }, [abandon])

  const cancel = useCallback((runId: string) => {
    setStopping(true)
    endpointService.cancelChecks(runId)
      .then(page => setRun(prev => (prev ? mergeRun(prev, page) : prev)))
      .catch(() => setStopping(false))
  }, [])

  const start = useCallback((scope: EndpointScope | null, payload: EndpointIn, opts?: { stored?: boolean }) => {
    clear()
    setTested(payload)
    setStartedAt(Date.now())
    setPending(true)
    const token = gate.begin()
    endpointService.startChecks(scope, payload, opts?.stored)
      .then(runId => {
        const landing = gate.land(token)
        if (landing === 'drop') {
          if (runId) endpointService.cancelChecks(runId).catch(() => {})
          return
        }
        if (!runId) {
          setStopping(false)
          setError('The server did not start a test. Please try again.')
          return
        }
        const first = queued(runId, payload.model ?? '')
        setRun(first)
        follow(first)
        if (landing === 'stop') cancel(runId)
      })
      .catch(e => {
        if (!gate.current(token)) return
        setStopping(false)
        setError(extractError(e, 'Could not start the test. Please try again.'))
      })
      .finally(() => { if (gate.current(token)) setPending(false) })
  }, [clear, follow, cancel, gate])

  const stop = useCallback(() => {
    if (pending) { gate.stop(); setStopping(true); return }
    if (run && isActive(run)) cancel(run.run_id)
  }, [run, pending, cancel, gate])

  return {
    run, catalog, total: catalog.length || 23, tested, startedAt, endedAt, error,
    running: pending || isActive(run), stopping, start, stop, clear,
  }
}
