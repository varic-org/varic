import { useCallback, useEffect, useState } from 'react'
import { toaster } from '@varic/ui'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { extractError } from '../../../utils/apiError'
import { isRecorded } from './setupThread'
import { stoppingNow } from './setupConversation'
import { publishSetupStatus } from './setupStatusBus'
import type { SetupStatus } from '../../../services/devtoolsService/setupTypes'

// What the SERVER says about this project, kept fresh — and "fresh" is the whole job, because
// a setup run no longer belongs to the page watching it. It starts itself at create, it
// outlives a closed tab, and a second Varic window on the same machine can start one this
// window knows nothing about. Everything here exists to stop this tab acting on a fact that
// stopped being true somewhere else.
//
// Three things move `status` on, and each one covers a case the others cannot:
//
//   · THE POLL — a run this tab did not start has no local phase change to react to, so
//     without it the running card stays on screen until somebody reloads by hand.
//   · FOCUS — the poll only arms while `running` is ALREADY true, so a window that was idle
//     when another one started a capture never learns. It came back to a live project with an
//     enabled button and pressed it into a refusal.
//   · THE CLOCK — 'just now' and 'yesterday' are drawn against a stamped `now`, and it used
//     to be stamped only by a load and by the poll. The poll stops when the run does, so the
//     last thing it printed froze there: "Varic tried this on its own just now", an hour on.
//     A minute's tick, in the page, because polling a server to move a clock is the wrong fix
//     for a clock.

export interface SetupStatusView {
  status: SetupStatus | null
  loading: boolean
  /** Whether varic has something saved for this project. Settable, because recording is a
   *  local act this tab already knows the answer to before the next status comes back. */
  recorded: boolean
  setRecorded: (v: boolean) => void
  /** A run is going that THIS TAB has no stream for: the create-time auto-try, or another
   *  window's. The two cases the "work this tab did not start" surface exists for. */
  serverRun: boolean
  /** Stop was taken by the server and the run has not ended yet. It clears when a STATUS
   *  READ says so, never when the request returns: a cooperative stop lands at the next
   *  command boundary, and a page that flips to "stopped" before the work does is the same
   *  lie the disconnect used to tell. */
  stopping: boolean
  /** Press Stop. EVERY Stop on this page, watched or not — the request, this flag and the
   *  re-read are one act, and the watched one only adds a pipe to release
   *  (`useSetupRun.letGo`). Resolves once the SERVER has taken it; REJECTS when the request
   *  never landed, and then nothing on the page has changed. */
  stopServerRun: () => Promise<void>
  /** The instant every relative phrase on the page is drawn against, so two lines in one
   *  paint never disagree. */
  now: number
  /** Re-read with the page's loading shell up. For a write this tab just made. */
  load: () => void
  /** Re-read WITHOUT the shell: a message delivered to a run this tab has no stream for. */
  refresh: () => void
}

export function useSetupStatus(projectId: number, streaming: boolean): SetupStatusView {
  const [status, setStatus] = useState<SetupStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [recorded, setRecorded] = useState(false)
  const [stopping, setStopping] = useState(false)
  const [now, setNow] = useState(() => Date.now())

  const take = useCallback((s: SetupStatus) => {
    setStatus(s)
    publishSetupStatus(projectId, s)
    setRecorded(isRecorded(s))
    setNow(Date.now())
    // `stopping` CLEARS HERE AND NOWHERE ELSE, because a status read is the only thing that
    // knows whether the command in flight has let go. It used to clear on an effect over
    // `serverRun`, which is a function of the status this page has NOT re-read since the
    // press — so a Stop on a run this tab was streaming set the flag and lost it on the very
    // next render, against a `running` that was still the stale pre-run false. The note that
    // says a stop lands between commands never appeared for the one stop anyone watches.
    if (!s.running) setStopping(false)
  }, [projectId])

  const load = useCallback(() => {
    setLoading(true)
    setupApi.getStatus(projectId)
      .then(take)
      .catch(e => toaster.create({ description: extractError(e), type: 'error' }))
      .finally(() => setLoading(false))
  }, [projectId, take])

  // The same read WITHOUT the shell: `loading` swaps the whole page for the spinner, which is
  // not what a background refresh may do — once every five seconds, for the length of a run.
  // A failure is swallowed for the same reason: nobody asked for this read.
  const refresh = useCallback(() => {
    setupApi.getStatus(projectId).then(take).catch(() => {})
  }, [projectId, take])

  useEffect(() => { load() }, [load])

  const serverRun = Boolean(status?.running) && !streaming

  // A new run this tab streams is not the one that was stopping: a Stop whose re-read landed
  // before the old run let go left this set, and the dock said "stopping" over the next run.
  useEffect(() => { if (streaming) setStopping(false) }, [streaming])

  // THE BRAKE, for every run — the create-time auto-try, another window's, this tab's own
  // after a stall, and this tab's own while it is streaming it. The POST is the whole act: it
  // sets a cooperative cancel the run notices at its next command boundary. What this adds is
  // the saying-so, and the re-read that lets the page find out when the run really ended —
  // without it `serverRun` stays false on a stale `running`, the poll never arms, and nothing
  // on the page can ever learn the stop landed.
  const stopServerRun = useCallback(
    () => setupApi.stop(projectId).then(() => { setStopping(true); refresh() }),
    [projectId, refresh],
  )

  const stoppingView = stoppingNow(stopping, status)

  // Also while QUEUED (R425): the box connecting is news no local event carries.
  const polling = serverRun || Boolean(status?.queued)
  useEffect(() => {
    if (!polling) return
    // Every second while a Stop lands: the run lets go within a second or two, and the page
    // must say so then, not on the next five-second tick.
    const id = setInterval(refresh, stoppingView ? 1000 : 5000)
    // It stops the moment `running` does, and on unmount: a dead tab polling a desktop
    // orchestrator forever is a cost with nobody to pay it back.
    return () => clearInterval(id)
  }, [polling, stoppingView, refresh])

  // Two windows on one project, and the button is the thing that goes wrong: window B starts
  // a capture, window A hears nothing, and A's "Set up again" is still enabled. Coming back to
  // a window is the one moment it is worth asking again — and it is free, unlike the poll.
  useEffect(() => {
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [refresh])

  // MINUTES, because that is the granularity every phrase on this page uses (`agoPhrase`).
  // Only while something time-relative is on screen: a live run says how long it has been
  // going, and a last attempt says how long ago it was. A skip carries no phrase and this
  // ticks for nothing on those — one timer a minute, against teaching this file a second copy
  // of `lastAttemptLine`'s state rules, which is the copy that would drift.
  const timed = serverRun || Boolean(status?.last_attempt)
  useEffect(() => {
    if (!timed) return
    const id = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(id)
  }, [timed])

  return { status, loading, recorded, setRecorded, serverRun, stopping: stoppingView, stopServerRun, now, load, refresh }
}
