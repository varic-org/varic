import { useCallback, useEffect, useRef, useState } from 'react'
import { toaster } from '@varic/ui'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { SETUP_QUEUED } from './unwatchedCopy'
import { answerThread, applyFrame, emptyThread, stopThread } from './setupThread'
import { continueThread, markQueued, maskSecrets, resumedThread, threadFromStatus, turnActive } from './setupConversation'
import { repliedThread } from './setupLive'
import type { SetupTalk } from '../../../services/devtoolsService/setupApi'
import type { SetupAsk, SetupLiveStatus, SetupStatus } from '../../../services/devtoolsService/setupTypes'
import type { Phase, ThreadState } from './setupThread'

// The one place a setup stream is driven. `setupApi` already owns framing, the stall
// budget and the terminal-frame guarantee, so what is left here is the clock and the
// abort handle — and both exist for the same reason: a stream that is stopped, or one
// whose last frame was 40 seconds ago, has to be able to SAY so.
//
// The clock is deliberately not in the reducer. `applyFrame` stays pure and testable;
// "when did that happen" is the caller's to stamp, exactly like the preview panel's
// lastActivityAt.

export interface SetupRun {
  thread: ThreadState
  /** A stream is open. Not the same as `thread.phase === 'running'` — a needs-you pause
   *  is still an open stream on the wire. */
  streaming: boolean
  /** Epoch ms of the last frame, for ActivityAge. Null when nothing is in flight. */
  lastActivityAt: number | null
  /** Whole seconds since the stream opened, ticking once a second while it is open. */
  elapsedS: number
  /** Epoch ms of the last press the server QUEUED (no box yet, R425), so the page re-reads. */
  queuedAt: number | null
  /** This tab's pipe to a conversation died while the run went on: the page follows it by
   *  the status until a stream is open again. */
  lost: boolean
  /** What the run is doing right now, from this tab's stream (`live_status` frames, R733). */
  live: SetupLiveStatus | null
  /** A fresh auto-try, nothing said: a new thread. */
  capture: (approve: string[]) => void
  replay: () => void
  /** Say something. To a live run it lands in THAT run, before its next step; with nothing
   *  live it starts one, this as its first message, continuing the same thread. */
  send: (text: string) => void
  /** Start the run that what was sent during a Stop opens (the server kept it). */
  resume: () => void
  /** Answer ask `id`: the run that asked carries on with it. */
  answer: (id: string, value: string) => void
  /** "I'll tell you how": nothing runs until the first send. */
  brief: () => void
  /** Rebuild the thread from the server's transcript (a reload, or a run this tab has no
   *  stream for). */
  seed: (status: SetupStatus) => void
  /** Let the stream go, AFTER the server has taken a Stop. It posts nothing: the press
   *  itself is `useSetupStatus.stopServerRun`, which owns the request, the `stopping` flag
   *  and the status re-read for a watched stop and an unwatched one alike. What is left here
   *  is the half only a watched stop has — a pipe to release and a transcript to mark.
   *
   *  NEVER CALL IT BEFORE THE POST LANDS. Aborting on its own means "I stopped watching":
   *  the run keeps its claim, carries on spending, and records itself if it verifies. */
  letGo: () => void
  reset: () => void
}

export function useSetupRun(projectId: number, onDelivered: () => void = () => {}): SetupRun {
  const [thread, setThread] = useState<ThreadState>(emptyThread)
  const [streaming, setStreaming] = useState(false)
  const [lastActivityAt, setLastActivityAt] = useState<number | null>(null)
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const [elapsedS, setElapsedS] = useState(0)
  const [queuedAt, setQueuedAt] = useState<number | null>(null)
  const [lost, setLost] = useState(false)
  const [live, setLive] = useState<SetupLiveStatus | null>(null)
  const controllerRef = useRef<AbortController | null>(null)
  // The thread a just-started run will begin from, claimed by the first frame that proves it
  // started. Null the rest of the time. Read and cleared OUTSIDE the state updater on
  // purpose: StrictMode invokes updaters twice and keeps the second result, so a ref touched
  // inside one answers differently on each pass.
  const startingRef = useRef<Phase | null>(null)
  const takeStart = useCallback((): ThreadState | null => {
    const phase = startingRef.current
    startingRef.current = null
    return phase ? { ...emptyThread(), phase } : null
  }, [])

  // Abort on unmount AND on project switch: a stream left running writes its frames into
  // the next project's thread, which is the worst kind of wrong — plausible and silent.
  useEffect(() => {
    setLive(null)
    return () => { controllerRef.current?.abort(); controllerRef.current = null }
  }, [projectId])

  // Counts only while a turn works: an open conversation idles on the person for minutes, and
  // "18 steps · 10m" read as ten minutes of work (Run 3).
  const working = turnActive(thread, streaming)
  const elapsedRef = useRef(0)
  elapsedRef.current = elapsedS
  useEffect(() => {
    if (!working || startedAt === null) return
    const base = elapsedRef.current
    const from = Date.now()
    const id = setInterval(() => setElapsedS(base + Math.floor((Date.now() - from) / 1000)), 1000)
    return () => clearInterval(id)
  }, [working, startedAt])

  const begin = useCallback(() => {
    controllerRef.current?.abort()
    setStreaming(true)
    const now = Date.now()
    setStartedAt(now)
    setElapsedS(0)
    setLastActivityAt(now)
    setLost(false)
  }, [])

  const onFrame = useCallback((frame: Parameters<typeof applyFrame>[1]) => {
    // Not the agent's activity and not a line of the thread: the status line's source.
    if (frame.event === 'live_status') { if (frame.status) setLive(frame.status); return }
    setLastActivityAt(Date.now())
    const started = takeStart()
    setThread(prev => applyFrame(started ?? prev, frame))
  }, [takeStart])

  const onDone = useCallback((frame: Parameters<typeof applyFrame>[1]) => {
    setStreaming(false)
    setLastActivityAt(null)
    controllerRef.current = null
    const started = takeStart()
    setThread(prev => applyFrame(started ?? prev, frame))
  }, [takeStart])

  const onError = useCallback((detail: string) => {
    setStreaming(false)
    setLastActivityAt(null)
    controllerRef.current = null
    // NOTHING STARTED, SO NOTHING IS REPLACED. A capture the server refuses -- another window
    // is already running one -- comes back as an error frame on this same stream, and the
    // refusal arrived AFTER the thread had been wiped: a transcript the person still needed
    // was destroyed by a request that never ran. The old thread stays and the error lands on
    // top of it.
    startingRef.current = null
    setThread(prev => applyFrame(prev, { kind: 'error', detail }))
  }, [])

  // The pipe died, the run did not. No failure card over a run that is still going: the page
  // says it is reconnecting and the status poll carries the thread from here.
  const onLost = useCallback(() => {
    setStreaming(false)
    setLastActivityAt(null)
    controllerRef.current = null
    startingRef.current = null
    setLost(true)
    onDelivered()
  }, [onDelivered])

  // Queued, not started: the thread is left exactly as it was, and the status carries the rest.
  const onQueued = useCallback(() => {
    setStreaming(false)
    setLastActivityAt(null)
    controllerRef.current = null
    startingRef.current = null
    setQueuedAt(Date.now())
    toaster.create({ description: SETUP_QUEUED })
  }, [])

  // Asked before anything started (which branch is the main one): nothing runs, the card shows.
  const onAsked = useCallback((asks: SetupAsk[]) => {
    setStreaming(false)
    setLastActivityAt(null)
    controllerRef.current = null
    startingRef.current = null
    setThread(prev => applyFrame(prev, { kind: 'event', event: 'waiting', pending: asks }))
  }, [])

  const capture = useCallback((approve: string[]) => {
    begin()
    startingRef.current = 'scanning'
    controllerRef.current = setupApi.capture(projectId, approve, onFrame, onDone, onError, onQueued, { onLost, onAsked })
  }, [projectId, begin, onFrame, onDone, onError, onQueued, onLost, onAsked])

  // Talking never aborts anything. The POST either lands in the live run (202, and that run's
  // own stream echoes it), or — nothing live — starts a run, and then THIS response is the
  // stream, adopted as the page's own. A failure to deliver to a run this tab is streaming is
  // a toast: the run is still going and the thread must go on saying so.
  const talk = useCallback((body: SetupTalk, open: (t: ThreadState) => ThreadState = continueThread) => {
    let c: AbortController | null = null
    const watching = () => controllerRef.current !== null && controllerRef.current !== c
    c = setupApi.talk(projectId, body, onFrame, onDone,
      detail => (watching() ? toaster.create({ description: detail, type: 'error' }) : onError(detail)),
      onQueued,
      {
        onDelivered,
        onReplied: reply => setThread(prev => repliedThread(prev, reply)),
        onNext: () => setThread(markQueued),
        onLost,
        onAsked,
        onOpen: () => {
          begin()
          controllerRef.current = c
          startingRef.current = null
          setThread(prev => (prev.phase === 'running' || prev.phase === 'needs-you' ? prev : open(prev)))
        },
      })
  }, [projectId, begin, onFrame, onDone, onError, onQueued, onDelivered, onLost, onAsked])

  // The echo is this tab's, MASKED: the raw text goes to the server, which saves any value it
  // carries as a project secret and masks its own copy. What paints here never holds one.
  const send = useCallback((text: string) => {
    setThread(prev => ({
      ...prev,
      phase: prev.phase === 'awaiting-brief' ? 'idle' : prev.phase,
      messages: [...prev.messages, { kind: 'you', text: maskSecrets(text), at: prev.steps.length, pending: true }],
    }))
    talk({ say: text })
  }, [talk])

  const resume = useCallback(() => talk({ say: '' }, resumedThread), [talk])

  const answer = useCallback((id: string, value: string) => {
    setThread(prev => answerThread(prev, id, value))
    talk({ answer: { id, value } })
  }, [talk])

  const brief = useCallback(() => setThread(prev => ({ ...prev, phase: 'awaiting-brief' })), [])
  const seed = useCallback((status: SetupStatus) => setThread(prev => threadFromStatus(status, prev)), [])

  const replay = useCallback(() => {
    begin()
    startingRef.current = 'running'
    controllerRef.current = setupApi.run(projectId, onFrame, onDone, onError)
  }, [projectId, begin, onFrame, onDone, onError])

  // Stopping is a decision, not a failure — the thread says "stopped", never "didn't
  // finish", and whatever already happened on the machine is still there.
  //
  // THE POST IS NOT HERE ANY MORE. It used to be, and the run ENDED as far as this page was
  // concerned the instant it returned — but a stop is cooperative and lands at the next
  // command boundary, minutes later. So nothing ever set `stopping` on the one stop a person
  // actually watches, nothing re-read the status, and 'Set up again' came back enabled on a
  // `running` this page had not re-read since before the run began. All three of those belong
  // to `stopServerRun`, which the unwatched Stop has used all along; this is now only what a
  // watched stop adds to it.
  const letGo = useCallback(() => {
    controllerRef.current?.abort()
    controllerRef.current = null
    setStreaming(false)
    setLastActivityAt(null)
    // 'idle', not 'failed'. Stopping is a decision, not a failure, and painting it red made
    // an already-recorded recipe read as broken on a surface the person had just asked to
    // stop looking at. It does NOT go through `error` either: that is the failure channel,
    // and the thread carries the stop as its own fact so the transcript survives it.
    setThread(stopThread)
  }, [])

  const reset = useCallback(() => {
    controllerRef.current?.abort()
    controllerRef.current = null
    startingRef.current = null
    setStreaming(false)
    setLastActivityAt(null)
    setElapsedS(0)
    setLive(null)
    setThread(emptyThread())
  }, [])

  return {
    thread, streaming, lastActivityAt, elapsedS, queuedAt, lost, live, capture, replay, send, resume, answer, brief, seed, letGo, reset,
  }
}
