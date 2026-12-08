import { useCallback, useMemo } from 'react'
import { toaster } from '@varic/ui'
import { STOP_FAILED } from './unwatchedCopy'
import type { SetupRecipe, SetupStatus } from '../../../services/devtoolsService/setupTypes'
import type { ThreadState } from './setupThread'

// WHICH OF THIS PAGE'S CONTROLS ARE REAL. One place, because every one of them is a claim
// about what the plane underneath will actually do, and four inferred copies of one fact is
// four copies that drift.
//
// A BRAKE IS A PROMISE, AND ONLY THE SERVER KNOWS WHETHER IT CAN BE KEPT. Stop is
// `{stop: true}` on `/setup/capture/`; the orchestrator sets its run's cancel, and the cloud
// sets the cancel of the box unit running it. So the SERVER says — `status.can_stop` — and
// nothing here infers it from `isLocal`. Absent means TRUE: the field is additive on a
// superset mirror, and an orchestrator that predates it is a local plane.
//
// ONE BRAKE. Stop lives in the dock and nowhere else, for a run this tab streams and for one
// it only sees in the status alike: two Stops for one act is how a person ends up pressing
// neither. `noTranscript` (`can_stop === false`) is a project whose setup is switched off —
// nothing there emits frames or takes a Stop.
//
// The derivation is a pure function of its inputs, exported and asserted by the tests; the
// hook adds the callback and the memo.

export interface GateInput {
  status: SetupStatus | null
  thread: ThreadState
  recipe: SetupRecipe | null
  /** This tab holds the pipe. */
  streaming: boolean
  /** `status.running`, and this tab is NOT the one streaming it. */
  serverRun: boolean
}

export interface DerivedGates {
  /** Whether a Stop may be DRAWN AT ALL. Never disabled-with-a-reason: there is no condition
   *  a person on the refusing plane could satisfy. */
  canStop: boolean
  /** This plane sends no per-step frames, so there is no transcript to show mid-run. */
  noTranscript: boolean
  /** A run is going, streamed here or not. The start controls hide while it is. */
  running: boolean
  /** Pressed while no box was connected: waiting for one, not running (R425). */
  queued: boolean
  /** First time here and nothing started: "Try it yourself" or "I'll tell you how". */
  chooser: boolean
  /** "I'll tell you how" was chosen (the server remembers it) and nothing has been sent. */
  awaitingBrief: boolean
  /** The transcript has something in it. On a no-transcript plane that is only ever a
   *  terminal outcome: an empty transcript is worse than none. */
  showThread: boolean
}

export function setupGates({ status, thread, streaming, serverRun }: GateInput): DerivedGates {
  const noTranscript = status?.can_stop === false
  const running = streaming || serverRun
  // Queued WITH a reason is waiting on the person (a key that is not connected), whatever
  // this tab's stream says: "Reading the repo…" sat over that reason for seven minutes.
  const queued = Boolean(status?.queued) && (!running || Boolean(status?.queued_reason))
  // A press that failed before anything ran (no Claude, say) is not a run: the choice stays.
  const neverRan = thread.phase === 'failed' && !thread.steps.length && !thread.scanned.length
  const fresh = !running && !queued && (thread.phase === 'idle' || neverRan) && !thread.stopped && !thread.messages.some(m => !m.status)
  return {
    canStop: !noTranscript,
    noTranscript,
    running,
    queued,
    chooser: Boolean(status?.first_time) && fresh,
    awaitingBrief: status?.mode === 'tell' && fresh,
    showThread: !noTranscript || Boolean(thread.error || thread.blockedBy || thread.runbook),
  }
}

export interface SetupGates extends DerivedGates {
  stop: () => void
}

export function useSetupGates(
  input: GateInput,
  stopServerRun: () => Promise<unknown>,
  letGo: () => void,
): SetupGates {
  // A stop is cooperative and lands at the next command boundary, so the POST is the whole
  // act: `stopServerRun` sets `stopping` and re-reads the status. What a watched stop adds is
  // a pipe to let go, AFTER the server took it — aborting first only stops the watching. A
  // press that reached nobody leaves the page showing a run that is still going, and says so.
  const stop = useCallback(() => {
    stopServerRun()
      .then(() => letGo())
      .catch(() => toaster.create({ description: STOP_FAILED, type: 'error' }))
  }, [stopServerRun, letGo])

  const { status, thread, recipe, streaming, serverRun } = input
  const derived = useMemo(
    () => setupGates({ status, thread, recipe, streaming, serverRun }),
    [status, thread, recipe, streaming, serverRun],
  )
  return { ...derived, stop }
}
