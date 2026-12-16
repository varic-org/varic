// The send path and everything that feeds it: the composer's attachment tray, the
// one sendMessage, and the per-message actions the transcript hands down.
//
// Three hooks, each called from the slot its first hook occupied in the single-file
// component, so hook order — and therefore effect and memo invalidation order — is
// unchanged. handleSend, handleExtractTickets and handleInvokeDevConsul are plain
// functions, so their position inside these hooks is free.
//
// Bodies are the pre-split code, unchanged.

import { useCallback, useEffect, useMemo, useRef } from 'react'
import { devtoolsService } from '../../../services'
import { armedEffort, ladderFor } from '../../../components/ModelPicker'
import {
  MAX_ATTACHMENTS, MAX_ATTACHMENT_BYTES, attachPolicy, buildPendingAttachment,
  imagesRefusedNote, partitionByPolicy, toOutgoing,
} from './attachments'
import { composeAnswersFence } from './helpers'
import { randomUUID } from '../../../utils/clientId'
import { releasesQueued, sendVerdict } from './queuedSend'
import type { QueuedSend } from './queuedSend'
import { isGeneralChat, mintClientKey, mintProvisionalKey, PROJECT_DEFAULT_MODEL } from './modes'
import type { CatalogModel } from '../../../components/modelCatalog'
import type { ChatScope } from '../../../services/devtoolsService'
import type { ComposedAnswer } from './QuestionsBlock'
import type { ChatState } from './chatState'
import type { ChatMode, Message, MicProps, PendingAttachment } from './types'

interface AttachmentsArgs {
  setAttachError: ChatState['setAttachError']
  setPendingAttachments: ChatState['setPendingAttachments']
  pendingAttachments: PendingAttachment[]
  /** The model this chat will ACTUALLY send on — the same row the mode roster is
      derived from. undefined = unknown (catalog loading, or a BYO id). */
  sendingRow: CatalogModel | undefined
}

function useAttachments({
  setAttachError, setPendingAttachments, pendingAttachments, sendingRow,
}: AttachmentsArgs) {
  const policy = useMemo(() => attachPolicy(sendingRow), [sendingRow])
  const modelLabel = sendingRow?.name ?? ''

  // A STAGED IMAGE THAT STOPPED BEING SENDABLE UNSTAGES ITSELF — the same shape as the
  // mode roster's self-disarm one file over. Switching from Claude to Gemini moves the
  // capability out from under an attachment already in the tray; leaving that for send
  // time is the exact failure this batch exists to delete, since the runner would eat it
  // and the user would learn from a status line after paying for the turn. It happens at
  // the moment of the switch instead, named, with the thumbnail still on screen beside
  // the sentence that says why it went.
  useEffect(() => {
    if (policy.images) return
    const dropped = pendingAttachments.filter(a => a.kind === 'image')
    if (dropped.length === 0) return
    dropped.forEach(a => a.objectUrl && URL.revokeObjectURL(a.objectUrl))
    setPendingAttachments(prev => prev.filter(a => a.kind !== 'image'))
    setAttachError(imagesRefusedNote(modelLabel, dropped.length, true))
  }, [policy.images, modelLabel, pendingAttachments])

  const addFiles = useCallback(async (files: File[]) => {
    if (files.length === 0) return
    // The OS picker's `accept` already omits images on a model that cannot read them,
    // but paste and drop carry no accept list at all — so the refusal lives HERE, on the
    // one seam all four entry points funnel through, rather than as four gates that can
    // come to disagree.
    const { accepted: sendable, refused } = partitionByPolicy(files, policy)
    if (refused.length) setAttachError(imagesRefusedNote(modelLabel, refused.length, false))
    if (sendable.length === 0) return
    const valid = sendable.filter(f => f.size <= MAX_ATTACHMENT_BYTES)
    if (valid.length < sendable.length) setAttachError('Some files exceed the 5 MiB limit and were skipped.')
    if (valid.length === 0) return
    const built = await Promise.all(valid.map(f => buildPendingAttachment(f, randomUUID())))
    setPendingAttachments(prev => {
      const room = MAX_ATTACHMENTS - prev.length
      if (room <= 0) {
        built.forEach(b => b.objectUrl && URL.revokeObjectURL(b.objectUrl))
        setAttachError(`You can attach up to ${MAX_ATTACHMENTS} files.`)
        return prev
      }
      const accepted = built.slice(0, room)
      if (built.length > room) {
        built.slice(room).forEach(b => b.objectUrl && URL.revokeObjectURL(b.objectUrl))
        setAttachError(`You can attach up to ${MAX_ATTACHMENTS} files.`)
      }
      return [...prev, ...accepted]
    })
  }, [policy, modelLabel])

  const removeAttachment = useCallback((id: string) => {
    setPendingAttachments(prev => {
      const target = prev.find(a => a.id === id)
      if (target?.objectUrl) URL.revokeObjectURL(target.objectUrl)
      return prev.filter(a => a.id !== id)
    })
  }, [])

  return { addFiles, removeAttachment, attachPolicy: policy }
}

interface SendPipelineArgs {
  scope: ChatScope
  streamId: MicProps['streamId']
  isLocal: boolean
  readOnly: boolean
  isRecording: boolean
  isTranscribing: boolean
  startChatStream: MicProps['startChatStream']
  refreshConversations: MicProps['refreshConversations']
  conversationId: string | null
  setConversationId: ChatState['setConversationId']
  provisionalKeyRef: ChatState['provisionalKeyRef']
  selectedModel: string
  selectedEffort: string | undefined
  selectedThinking: boolean
  catalog: ChatState['catalog']
  chatDefaultModel: string | undefined
  /** `chat_effort_runtimes` — see `ladderFor`. */
  chatEffortRuntimes: string[] | undefined
  mode: ChatMode | null
  /** The conversation's source narrowing, or undefined while nobody has narrowed it —
      which is what makes "every source, including tomorrow's" the default on the wire. */
  sources: string[] | undefined
  input: string
  setInput: ChatState['setInput']
  pendingAttachments: PendingAttachment[]
  setPendingAttachments: ChatState['setPendingAttachments']
  setAttachError: ChatState['setAttachError']
  setConvStats: ChatState['setConvStats']
  setStopReady: ChatState['setStopReady']
  stopReadyRef: ChatState['stopReadyRef']
  loading: boolean
  messagesLoading: boolean
  baseMessages: Message[]
  loadConversation: (id: string) => void
  rePin: () => void
}

function useSendPipeline({
  scope, streamId, isLocal, readOnly, isRecording, isTranscribing,
  startChatStream, refreshConversations,
  conversationId, setConversationId, provisionalKeyRef, selectedModel, selectedEffort,
  selectedThinking, catalog, chatDefaultModel, chatEffortRuntimes, mode, sources, input, setInput, pendingAttachments,
  setPendingAttachments, setAttachError, setConvStats, setStopReady, stopReadyRef,
  loading, messagesLoading, baseMessages, loadConversation, rePin,
}: SendPipelineArgs) {
  // The one send path: handleSend feeds it from the composer state; handleRetry
  // feeds it the reconstructed last user message. Same stream mechanics either way.
  // Composer clearing lives in handleSend, NOT here — a retry sends transcript-sourced
  // text and must never destroy a draft the user is typing.
  // `modeOverride`: the answers send re-arms the mode its ASKING turn ran under, whatever
  // the chip says now — the ask came from a plan turn, so the reply is one too. Disarming
  // the chip after an ask must not turn the answer into an ordinary chat message.
  const sendMessage = useCallback((text: string, atts: PendingAttachment[], modeOverride?: ChatMode, retry = false) => {
    const outgoing = atts.map(toOutgoing)
    // Optimistic bubble carries the thumbnails via the local object-URL (images) —
    // replaced by the server serve-route on the next conversation reload.
    const optimisticAttachments = atts.map(a => ({
      id: a.id,
      kind: a.kind,
      media_type: a.media_type,
      name: a.name,
      size: a.size,
      url: a.objectUrl ?? '',
    }))

    // The buffer key: an existing conversation uses its real id; a brand-new one uses a
    // stable provisional key until the parent re-keys it to the server id on done.
    let convKey = conversationId
    if (!convKey) {
      convKey = mintProvisionalKey(streamId ?? null)
      provisionalKeyRef.current = convKey
    }

    // Phase 2a: tag the user bubble with the viewport it targets (mobile/tablet only) — the
    // transcript shows "→ Tablet". s.activeViewport is the same value the composer header shows
    // and the parent routes on, so the tag can't lie. Desktop/pure-chat stay untagged.
    // GENERAL CARRIES NO MODE. Its roster is empty, so nothing can arm one here — but two
    // other paths could still stamp one: a sticky mode surviving the beat before the
    // self-disarm effect runs, and `modeOverride`, which re-arms whatever the ASKING turn
    // ran under (a General transcript can hold a mode-stamped turn from before the split).
    const sentMode = isGeneralChat(streamId) ? undefined : (modeOverride ?? mode ?? undefined)
    // clientKey: stable React identity for the session (see Message.clientKey)
    // — the provisional→real re-key must not remount this turn's subtree.
    // A retry answers the user bubble already on screen: it adds only the answer's.
    const optimistic: Message[] = [
      // The mode stamp is the SENT value, not the current chip state: disarming
      // after a send must not retroactively un-label the turn it ran on.
      ...(retry ? [] : [{ role: 'user', content: text, clientKey: mintClientKey(), mode: sentMode, attachments: optimisticAttachments.length ? optimisticAttachments : undefined } as Message]),
      { role: 'assistant', content: '', clientKey: mintClientKey() },
    ]

    rePin()   // SENDING states intent: always scroll to bottom and follow again
    // Stop works the moment it shows: Stop means the AI stops, however soon it is pressed.
    stopReadyRef.current = true
    setStopReady(true)

    // The fetch loop lives in the parent (survives this ChatTab unmounting). It fills the
    // buffer under convKey; ChatTab renders it via reconciliation. onDone runs in the parent
    // closure regardless of mount state, then calls back here to reconcile view + stats.
    // Effort rides the send through armedEffort() — the SAME derivation the
    // picker renders by, so what the composer shows armed is exactly what goes
    // on the wire (FB-19 honest contract). A laddered model always carries a
    // level (its own default when nothing was chosen); a ladder-less one never
    // does. The on-the-ladder guard survives inside armedEffort as the safety
    // check against a stale stored value — it just can no longer produce an
    // absent effort for a laddered row.
    const sentModel = selectedModel || PROJECT_DEFAULT_MODEL
    const sentRow = catalog.find(m => m.id === sentModel)
    const sentEffort = armedEffort(
      sentRow, ladderFor(sentRow, { effortRuntimes: chatEffortRuntimes }), selectedEffort)
    // Thinking rides only when armed AND the sent model has the toggle seam
    // (capability) AND this is the local surface (the Agent SDK is the seam;
    // cloud has none) — mirror of the effort gate above.
    const sentThinking = isLocal && selectedThinking
      && sentRow?.capabilities?.includes('thinking-toggle') ? true : undefined
    // The runtime dialect this turn runs on, from the catalog — a project-default
    // send ('' model) resolves through the server-named default. Gates the
    // trace's non-claude honesty chrome; unknown stays undefined (no claims).
    const sentRuntime = (sentRow ?? catalog.find(m => m.id === chatDefaultModel))?.runtime

    startChatStream(convKey, {
      message: text,
      runtime: sentRuntime,
      // '' (no explicit choice) — both planes forward '' and the server resolves the
      // project's own default (provider-pin aware).
      model: sentModel,
      effort: sentEffort,
      thinking: sentThinking,
      // Absent when unarmed — the key only exists on the wire when the send
      // genuinely carries the capability.
      mode: sentMode,
      streamId: streamId ?? null,
      attachments: outgoing,
      // Absent until someone narrows this conversation — an untouched chat consults every
      // source the project has, not the set that existed when it started.
      sources,
      optimistic,
      retry,
      // Seed the buffer with the history currently on screen so a new turn never hides it. Use
      // the reconciled view (buffer-or-server) minus any synthetic ticket-draft bubble.
      priorMessages: baseMessages,
      onError: refreshConversations,
      onDone: (convId, compacted, context) => {
        if (context) setConvStats(s => ({ ...s, context }))
        stopReadyRef.current = false
        setStopReady(false)
        provisionalKeyRef.current = null
        refreshConversations()
        if (compacted) {
          // Re-fetch so the compact divider appears at the correct position
          loadConversation(convId)
        } else {
          setConversationId(convId)
          // Update cumulative stats after new assistant message
          devtoolsService.getConversationMessages(convId, scope)
            .then(({ total_input_tokens, total_output_tokens, total_tokens_used, total_cost_usd, context: ctx }) => {
              setConvStats(s => ({ tokens: total_tokens_used, input: total_input_tokens, output: total_output_tokens, cost: total_cost_usd, context: ctx ?? s.context }))
            })
            .catch(() => {})
        }
      },
    })
  }, [conversationId, streamId, selectedModel, isLocal,
      catalog, chatDefaultModel, chatEffortRuntimes, selectedEffort, selectedThinking, mode, sources, startChatStream, baseMessages,
      refreshConversations, loadConversation, scope])

  const queuedSendRef = useRef<QueuedSend | null>(null)
  const handleSend = () => {
    // Shipped-stream lock — protects the Enter-key path and any stale closure.
    if (readOnly) return
    // Voice must not interleave with send — the transcript arrives async, so sending
    // mid-record/transcribe would drop it. Make the user finish the mic first.
    if (isRecording || isTranscribing) return
    const text = input.trim()
    // `messagesLoading`: a send while this conversation's history is still loading WAITS for
    // it. During that window the server-loaded `messages` are empty, so a new buffer would be
    // seeded WITHOUT history and — because the load's eviction is skipped once the buffer goes
    // `loading` — the history would stay hidden. Send reads enabled throughout, so the press
    // is held and released by the effect below, never dropped.
    const verdict = sendVerdict({
      hasContent: !!text || pendingAttachments.length > 0, loading, messagesLoading,
    })
    if (verdict === 'queue') queuedSendRef.current = { conversationId }
    if (verdict !== 'send') return
    // Phase 2a serialize: a non-desktop size is mid-draw and the abort slot is shared — block the
    // send (the composer also disables it + shows a tooltip; this guards the Enter/stale path).
    sendMessage(text, pendingAttachments)
    // The composer was consumed by THIS path — clear it here (never in sendMessage,
    // which retry also feeds without touching the draft).
    setInput('')
    setPendingAttachments([])
    setAttachError(null)
  }

  useEffect(() => {
    if (messagesLoading) return
    const queued = queuedSendRef.current
    queuedSendRef.current = null
    if (releasesQueued(queued, conversationId, messagesLoading)) handleSend()
  }, [messagesLoading])  // released once, by the load ending; handleSend is this render's

  return { sendMessage, handleSend }
}

interface MessageActionsArgs {
  projectId: number | null
  streamId: MicProps['streamId']
  readOnly: boolean
  isRecording: boolean
  isTranscribing: boolean
  loading: boolean
  messagesLoading: boolean
  extracting: boolean
  displayMessages: Message[]
  conversationId: string | null
  activeConvKey: string | null
  bufferWins: boolean
  getBuffer: MicProps['getBuffer']
  bumpBuffer: MicProps['bumpBuffer']
  startExtract: MicProps['startExtract']
  onTicketsCreated: MicProps['onTicketsCreated']
  refreshConversations: MicProps['refreshConversations']
  councilLoading: boolean
  setCouncilLoading: ChatState['setCouncilLoading']
  setMessages: ChatState['setMessages']
  sendMessage: (text: string, atts: PendingAttachment[], modeOverride?: ChatMode, retry?: boolean) => void
  rePin: () => void
}

function useMessageActions({
  projectId, streamId, readOnly, isRecording, isTranscribing,
  loading, messagesLoading, extracting, displayMessages, conversationId, activeConvKey,
  bufferWins, getBuffer, bumpBuffer, startExtract, onTicketsCreated, refreshConversations,
  councilLoading, setCouncilLoading, setMessages, sendMessage, rePin,
}: MessageActionsArgs) {
  // Answering an ask is an ORDINARY send (§4) — one message carrying one varic-answers
  // block, down the same path as everything else. It deliberately does NOT touch the
  // composer: whatever the user was typing survives pressing "Send answers", because the
  // composer is never locked by an ask and free text is always a legal alternative.
  const handleSubmitAnswers = useCallback((answers: ComposedAnswer[]) => {
    if (readOnly || isRecording || isTranscribing) return
    if (loading || messagesLoading) return
    sendMessage(composeAnswersFence(answers), [], 'plan')
  }, [readOnly, isRecording, isTranscribing, loading, messagesLoading, sendMessage])

  // Retry payload for a turn that ended in role=error: the last user message's text,
  // but ONLY when it is reconstructable. Attachments can't be rebuilt from serve-route
  // URLs (the outgoing base64 was consumed on the original send), so a turn with
  // attachments renders the card without the button — never a dead button.
  const retryText = useMemo(() => {
    const last = displayMessages[displayMessages.length - 1]
    if (!last || last.role !== 'error' || last.fromExtract) return null
    for (let i = displayMessages.length - 2; i >= 0; i--) {
      const m = displayMessages[i]
      if (m.role === 'user') {
        if (m.attachments?.length) return null
        return m.content.trim() ? m.content : null
      }
    }
    return null
  }, [displayMessages])

  const handleRetry = useCallback(() => {
    if (readOnly || loading || messagesLoading) return
    // Voice must not interleave with send — same mandatory gate as handleSend.
    if (isRecording || isTranscribing) return
    if (!retryText) return
    sendMessage(retryText.trim(), [], undefined, true)
  }, [readOnly, loading, messagesLoading, isRecording, isTranscribing, retryText, sendMessage])

  const handleExtractTickets = () => {
    if (readOnly) return
    if (!conversationId || extracting || loading) return
    // Extract runs against a persisted conversation (real id = buffer key). Lifted into the
    // parent so its result survives a tab switch: it lands in buffer.ticketDraft and renders
    // as a ticket-draft bubble via reconciliation. startExtract creates the buffer on demand
    // when this conversation never streamed in-session (e.g. loaded straight from server).
    rePin(); startExtract(conversationId, conversationId, streamId ?? null)  // rePin: an APPEND the user asked for — unpinned, the draft's CTA lands below the fold
  }

  // "Draft fix tickets" on a review with findings — the SAME extract flow, seeded from the
  // review message instead of the whole transcript. Everything downstream (draft bubble →
  // approve → POST /tickets/batch/) is untouched; a review carries no plan_id, because it
  // is not a document with a revision to stamp.
  const handleDraftFixTickets = useCallback((reviewId: string) => {
    if (readOnly) return
    if (!conversationId || extracting || loading) return
    rePin(); startExtract(conversationId, conversationId, streamId ?? null, { reviewId })
  }, [readOnly, conversationId, extracting, loading, startExtract, streamId, rePin])

  const handleInvokeDevConsul = () => {
    if (readOnly || projectId === null) return
    if (!conversationId || councilLoading || loading) return
    setCouncilLoading(true)
    // Write to whichever list is on screen: while a just-finished turn's buffer is
    // authoritative, local messages are hidden and the consul's card and error never showed.
    const b = activeConvKey ? getBuffer(activeConvKey) : undefined
    const edit = (fn: (prev: Message[]) => Message[]) => {
      if (b && bufferWins) { b.messages = fn(b.messages); bumpBuffer() } else setMessages(fn)
    }

    let councilMsgIndex = -1
    edit(prev => {
      councilMsgIndex = prev.length
      return [...prev, { role: 'dev-consul' as const, content: '' }]
    })

    let accumulated = ''
    devtoolsService.streamDevConsul(conversationId, projectId, undefined, {
      onText: (chunk) => {
        accumulated += chunk
        edit(prev => prev.map((msg, idx) =>
          idx === councilMsgIndex ? { ...msg, content: msg.content + chunk } : msg
        ))
      },
      onError: (error) => {
        edit(prev => [...prev, { role: 'error', content: error }])
        setCouncilLoading(false)
      },
      onDone: () => {
        setCouncilLoading(false)
        if (accumulated) {
          devtoolsService.createMessage(conversationId, 'dev-consul', accumulated, projectId).catch(() => {})
        }
      },
    })
  }

  // useCallback, and it is not cosmetic: this and `handleToggleHighlight` are in the
  // renderedMessages dep array, so a plain arrow here made that memo miss on EVERY
  // render. Chat input state lives in this component, so every keystroke — and every
  // one of the hundreds of delta frames in a turn — re-ran the fence decoders and
  // splitForRender across the whole transcript, and minted fresh msg objects that
  // defeat MessageBubble's React.memo and make ReactMarkdown re-parse. (PR #451)
  const handleTicketsDraftCreated = useCallback((_msgIndex: number, ticketIds: string[]) => {
    // The draft bubble is sourced from the parent buffer's ticketDraft (appended in
    // displayMessages), so clearing it there removes the bubble. Append the success line to
    // whichever list is currently authoritative (buffer if it's winning, else local) so it's
    // visible immediately regardless of whether a just-finished chat buffer still holds.
    const success: Message = { role: 'success', content: `${ticketIds.length} ticket${ticketIds.length !== 1 ? 's' : ''} created: ${ticketIds.join(', ')}` }
    const b = activeConvKey ? getBuffer(activeConvKey) : undefined
    if (b) {
      // Mutating the parent-owned buffer in place doesn't re-render on its own — bump the
      // parent store so the draft bubble clears and (if the buffer is authoritative) the
      // success line paints immediately, not incidentally via the async refresh below.
      b.ticketDraft = null
      if (bufferWins) b.messages = [...b.messages, success]
      else setMessages(prev => [...prev, success])
      bumpBuffer()
    } else {
      setMessages(prev => [...prev, success])
    }
    // Close the loop for a Build that STARTED in the plan pane: the parent owns
    // the plan→tickets link, because the card and the pane both display it.
    onTicketsCreated?.(ticketIds)
    refreshConversations()
  }, [activeConvKey, onTicketsCreated, refreshConversations])

  const handleToggleHighlight = useCallback(async (messageId: string) => {
    if (projectId === null) return
    // Read the current value from the UPDATER, never from a captured `messages`.
    let originalHighlighted = false
    setMessages(prev => {
      originalHighlighted = prev.find(m => m.id === messageId)?.highlighted ?? false
      return prev.map(m => m.id === messageId ? { ...m, highlighted: !originalHighlighted } : m)
    })
    try {
      const { highlighted } = await devtoolsService.toggleHighlight(messageId, projectId)
      setMessages(prev => prev.map(m => m.id === messageId ? { ...m, highlighted } : m))
    } catch {
      setMessages(prev => prev.map(m => m.id === messageId ? { ...m, highlighted: originalHighlighted } : m))
    }
    // FUNCTIONAL UPDATE, so `messages` is not a dependency. Keying on it re-minted this
    // callback on every streaming delta (setMessages replaces the array each frame), which
    // re-invalidated the transcript memo the useCallback was added to protect — the fix
    // was real and ineffective. (PR #451 review 2)
  }, [projectId])

  return {
    handleSubmitAnswers, retryText, handleRetry, handleExtractTickets,
    handleDraftFixTickets, handleInvokeDevConsul, handleTicketsDraftCreated,
    handleToggleHighlight,
  }
}

export { useAttachments, useSendPipeline, useMessageActions }
