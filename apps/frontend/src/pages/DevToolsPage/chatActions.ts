// The lifted chat pipeline: buffer adoption (remount re-bind) and the send and stop drivers.
// Parent-owned so a turn keeps streaming into chatBuffersRef after ChatTab unmounts.
//
// Which buffer belongs to this view is decided by the pure helpers in ChatTab/chatBuffers.ts.

import { useCallback } from 'react'
import type { Dispatch, MutableRefObject, SetStateAction } from 'react'
import { devtoolsService } from '../../services'
import { isWorkspaceScope, scopeKey } from '../../services/devtoolsService'
import type { ChatScope } from '../../services/devtoolsService'
import { answerEnded, answerStarted } from '../../components/TeamNudge/store'
import { isAppBackendHost } from '../../utils/runnerStatus'
import { attachTrace, isLivenessStatus, weaveNarration, weaveStatus } from './ChatTab/trace'
import { toSourcesUsed } from './ChatTab/sourcesConsulted'
import { toTurnFiles } from './ChatTab/turnFiles'
import type { Message, StartChatArgs, StreamBuffer } from './ChatTab/types'
import { mintClientKey } from './ChatTab/modes'
import { bufferAt, dismissBuffers, findActiveBufferKey as findActive, rekeyBuffer, sweepProvisional, turnMessages } from './ChatTab/chatBuffers'

function useChatActions({
  chatScope, chatBuffersRef, bumpBuffers, isLocal, setLastRekey,
}: {
  // Where a turn is sent: the project, else the workspace (a chat with no project).
  chatScope: ChatScope | null
  chatBuffersRef: MutableRefObject<Map<string, StreamBuffer>>
  bumpBuffers: () => void
  isLocal: boolean
  setLastRekey: Dispatch<SetStateAction<{ from: string; to: string } | null>>
}) {
  // Remount re-bind: ChatTab loses its conversation when it unmounts. On remount it asks
  // for this view's live buffer — still streaming, or finished while the tab was away — and
  // re-binds to it. A buffer is this view's only in its own project or workspace.
  const scope = chatScope === null ? null : scopeKey(chatScope)
  // The desktop backend runs this turn — a project on this computer, or a workspace chat on
  // the desktop — so the turn outlives its stream and Stop must be said, not just aborted.
  const localTurn = isLocal || (chatScope !== null && isWorkspaceScope(chatScope) && isAppBackendHost())
  const findActiveBufferKey = useCallback(() => findActive(chatBuffersRef.current, scope), [scope])

  // Force a re-render after ChatTab mutates a parent-owned buffer in place.

  // Explicit New Chat: bar this view's finished/idle buffers from remount re-adoption.
  const dismissBuffer = useCallback(() => dismissBuffers(chatBuffersRef.current, scope), [scope])

  const startChatStream = useCallback((convKey: string, args: StartChatArgs) => {
    if (chatScope === null) return
    const key = convKey
    const provisional = key.startsWith('new:')
    // A retry of a failed brand-new turn mints a fresh 'new:' key. Evict any prior provisional
    // buffer of this view that never got a real id (errored first turn) so orphans don't
    // accumulate in the Map or skew the finished-buffer heuristic.
    if (provisional) sweepProvisional(chatBuffersRef.current, scopeKey(chatScope), key)
    let buf = chatBuffersRef.current.get(key)
    if (!buf) {
      // Seed a NEW buffer with the conversation's already-loaded history: the buffer WINS the
      // display while it has messages, so without the seed an existing conversation's history
      // would vanish the moment a new turn starts streaming (and stay hidden until the buffer
      // is evicted by a reload). A brand-new conversation passes no priorMessages ⇒ starts empty.
      buf = {
        scope: scopeKey(chatScope),
        conversationId: provisional ? null : key,
        messages: turnMessages(args.priorMessages ?? [], args.optimistic, args.retry),
        loading: true,
        toolStatus: null,
        trace: [],
        traceStartedAt: Date.now(),
        traceRuntime: args.runtime,
        streamingProgress: 0,
        abortController: null,
      }
      chatBuffersRef.current.set(key, buf)
    } else {
      // An existing buffer already holds this conversation's turns — append to it. But if it was
      // evicted (messages cleared by a reload) yet still in the Map, re-seed from history so the
      // new turn doesn't render alone.
      const base = buf.messages.length > 0 ? buf.messages : (args.priorMessages ?? [])
      buf.messages = turnMessages(base, args.optimistic, args.retry)
      buf.loading = true
      // Fresh turn ⇒ fresh trace. Prior turns' traces already moved onto their messages.
      buf.trace = []
      buf.traceStartedAt = Date.now()
      buf.traceRuntime = args.runtime
    }
    // The key this turn's buffer is under NOW: re-keyed to the real id when the server names
    // the conversation (its first frame on this computer, else the done frame), keeping the
    // SAME buffer object so in-flight reads stay attached.
    let cur = key
    const rekey = (convId: string) => {
      if (!rekeyBuffer(chatBuffersRef.current, cur, convId)) return
      // Publish the re-key so a ChatTab that adopted the provisional key re-binds to the
      // real conversation id.
      setLastRekey({ from: cur, to: convId })
      cur = convId
    }
    const turn = buf
    answerStarted(turn)
    buf.abortController = devtoolsService.streamChatMessage(
      provisional ? null : key,
      args.message,
      chatScope,
      (delta) => {
        const b = chatBuffersRef.current.get(cur)
        if (!b) return
        b.toolStatus = null
        const last = b.messages[b.messages.length - 1]
        b.messages = [...b.messages.slice(0, -1), { ...last, content: last.content + delta }]
        // The delta ALSO weaves into the trace as narration (the woven flow
        // renders it; the done frame promotes the final round into the bubble).
        // Round boundaries exist only on the LOCAL wire — cloud re-chunks one
        // answer, so there its fragments coalesce. Content accumulation above
        // stays untouched — persistence, copy and reload read the full text.
        b.trace = weaveNarration(b.trace, delta, localTurn)
        b.streamingProgress += 1
        bumpBuffers()
      },
      (status, meta) => {
        const b = chatBuffersRef.current.get(cur)
        if (!b) return
        // Live newest status (also feeds the footer strip + the ephemeral
        // 'Thinking…' row). Real action statuses are WOVEN append-only into
        // b.trace (start+result pair into one step via {kind:'result'}) — never
        // replaced mid-read; pure-liveness statuses show live but are never
        // retained/counted (trace.ts LIVENESS_STATUSES).
        b.toolStatus = status
        if (!isLivenessStatus(status)) {
          b.trace = weaveStatus(b.trace, status, meta)
          // A new row moves the transcript's live edge — drive the same
          // bottom-pinned auto-scroll path deltas do.
          b.streamingProgress += 1
        }
        bumpBuffers()
      },
      (convId, _msgId, compacted, tokenData, sources, context) => {
        answerEnded(turn)
        const b = chatBuffersRef.current.get(cur)
        if (!b) return
        b.loading = false
        b.toolStatus = null
        b.streamingProgress = 0
        b.abortController = null
        if (tokenData && (tokenData.tokens_input != null || tokenData.tokens_output != null || tokenData.cost_usd != null)) {
          const last = b.messages[b.messages.length - 1]
          if (last && last.role === 'assistant') {
            b.messages = [...b.messages.slice(0, -1), { ...last, tokens_input: tokenData.tokens_input, tokens_output: tokenData.tokens_output, cost_usd: tokenData.cost_usd, model_used: tokenData.model_used }]
          }
        }
        // Attach the finished turn's trace to ITS message so every turn keeps
        // its own trace in-session scrollback (the buffer's array is per-turn
        // state). MERGE, never replace: a done frame racing a Stop must not
        // clobber the stop-attached events with only the late tail (belt to the
        // reader-loop aborted-guard's braces).
        if (b.trace.length) {
          const last = b.messages[b.messages.length - 1]
          if (last && last.role === 'assistant') {
            b.messages = [...b.messages.slice(0, -1),
              attachTrace(last, b.trace, { startedAt: b.traceStartedAt, runtime: b.traceRuntime })]
          }
          b.trace = []
        }
        // WHAT THE TURN CONSULTED — attached to ITS message, so the account scrolls back
        // with the answer it belongs to rather than describing "the last turn". Validated
        // at this seam: a project with no connected source sends no key, `toSourcesUsed`
        // returns null, and nothing is attached or rendered.
        const used = toSourcesUsed(sources)
        if (used) {
          const last = b.messages[b.messages.length - 1]
          if (last && last.role === 'assistant') {
            b.messages = [...b.messages.slice(0, -1), { ...last, sources: used }]
          }
        }
        // WHAT THE TURN WROTE — the download row (R412). Read off the SAME key the
        // account came from and attached to the same message, so the file scrolls back
        // with the answer that promised it. Independent of `used` above: a project with
        // no connected source can still write a file, and its frame has no `used` key.
        const files = toTurnFiles(sources?.files)
        if (files.length) {
          const last = b.messages[b.messages.length - 1]
          if (last && last.role === 'assistant') {
            b.messages = [...b.messages.slice(0, -1), { ...last, files }]
          }
        }
        rekey(convId)
        args.onDone?.(convId, compacted, context)
        bumpBuffers()
      },
      (error) => {
        answerEnded(turn)
        const b = chatBuffersRef.current.get(cur)
        if (!b) return
        b.loading = false
        b.toolStatus = null
        b.streamingProgress = 0
        b.abortController = null
        const last = b.messages[b.messages.length - 1]
        // The failed turn's trace rides the error message (rendered frozen-
        // expanded above the card); the step still running at the error gets
        // state 'failed' (danger ×, '— didn’t finish').
        // clientKey (belt): a failed first turn's error card + trace must
        // survive a late re-key exactly like a finished turn's.
        const errMsg: Message = { role: 'error', content: error, clientKey: mintClientKey() }
        const withTrace = b.trace.length
          ? attachTrace(errMsg, b.trace,
              { startedAt: b.traceStartedAt, runtime: b.traceRuntime, failed: true })
          : errMsg
        b.trace = []
        // Live pipe: a mid-stream error arrives AFTER real streamed text. Only the
        // empty placeholder is replaced; partial narration/answer stays above the
        // error card (the server persists that same partial, so a reload agrees).
        b.messages = last && last.role === 'assistant' && last.content === ''
          ? [...b.messages.slice(0, -1), withTrace]
          : [...b.messages, withTrace]
        const truer = args.onError?.(error)
        if (truer) {
          void truer.then((said) => {
            const now = chatBuffersRef.current.get(cur)
            if (!said || !now) return
            now.messages = now.messages.map(m => (m.clientKey === errMsg.clientKey ? { ...m, content: said } : m))
            bumpBuffers()
          })
        }
        bumpBuffers()
      },
      args.model,
      args.attachments,
      args.effort,
      args.thinking,
      localTurn,  // arms the byte-silence watchdog + background-save copy (local live pipe only)
      args.sources,
      (convId) => { rekey(convId); bumpBuffers() },
    )
    bumpBuffers()
  }, [chatScope, scope, bumpBuffers, localTurn])

  const stopChatStream = useCallback((convKey: string) => {
    const b = bufferAt(chatBuffersRef.current, convKey)
    if (!b) return
    answerEnded(b)
    // Told to stop BEFORE the stream is dropped: on this computer a dropped stream alone
    // means "still finish and save it" to the server.
    if (b.abortController && chatScope !== null) devtoolsService.stopChatTurn(b.abortController, chatScope)
    b.abortController?.abort()
    b.abortController = null
    b.loading = false
    b.toolStatus = null
    // Stop = keep what was said, not un-see it: keep the stopped turn's trace by
    // attaching it to the partial assistant message (same merge move as the
    // done frame). The still-running step settles as 'stopped': muted
    // '— stopped', never danger — stopping isn't failure, and it isn't
    // 'done' either.
    // With no step yet the marker still lands, so a stopped turn never reads as silence.
    const last = b.messages[b.messages.length - 1]
    if (last && last.role === 'assistant') {
      b.messages = [...b.messages.slice(0, -1),
        attachTrace(last, b.trace, { startedAt: b.traceStartedAt, runtime: b.traceRuntime, stopped: true })]
    }
    b.trace = []
    b.streamingProgress = 0
    bumpBuffers()
  }, [chatScope, bumpBuffers])

  return {
    findActiveBufferKey, dismissBuffer,
    startChatStream, stopChatStream,
  }
}

export { useChatActions }
