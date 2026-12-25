// The send path and everything that feeds it: the composer's attachment tray, the
// one sendMessage, and the retry the transcript hands down.

import { useCallback, useEffect, useMemo, useRef } from 'react'
import { devtoolsService } from '../../../services'
import { armedEffort, ladderFor } from '../../../components/ModelPicker'
import {
  MAX_ATTACHMENTS, MAX_ATTACHMENT_BYTES, attachPolicy, buildPendingAttachment,
  imagesRefusedNote, partitionByPolicy, toOutgoing,
} from './attachments'
import { randomUUID } from '../../../utils/clientId'
import { closedRefusal, refusedLine } from './chatSources'
import type { ChatSource } from './chatSources'
import { releasesQueued, sendVerdict } from './queuedSend'
import type { QueuedSend } from './queuedSend'
import { mintClientKey, mintProvisionalKey } from './modes'
import type { CatalogModel } from '../../../components/modelCatalog'
import type { ChatScope } from '../../../services/devtoolsService'
import type { ChatState } from './chatState'
import type { Message, MicProps, PendingAttachment } from './types'

interface AttachmentsArgs {
  setAttachError: ChatState['setAttachError']
  setPendingAttachments: ChatState['setPendingAttachments']
  pendingAttachments: PendingAttachment[]
  /** The model this chat will ACTUALLY send on. undefined = unknown (catalog loading, or
      an id the catalog does not list). */
  sendingRow: CatalogModel | undefined
}

function useAttachments({
  setAttachError, setPendingAttachments, pendingAttachments, sendingRow,
}: AttachmentsArgs) {
  const policy = useMemo(() => attachPolicy(sendingRow), [sendingRow])
  const modelLabel = sendingRow?.name ?? ''

  // A staged image that stopped being sendable unstages itself, at the moment the model
  // is switched and with the reason said, never at send time.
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
  /** The conversation's source narrowing, or undefined while nobody has narrowed it —
      which is what makes "every source, including tomorrow's" the default on the wire. */
  sources: string[] | undefined
  /** The picker's rows, and a read of them again: what a refused send is checked against. */
  sourceRows: ChatSource[] | null
  reloadSources: () => Promise<ChatSource[] | null>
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
  scope, isLocal, readOnly, isRecording, isTranscribing,
  startChatStream, refreshConversations,
  conversationId, setConversationId, provisionalKeyRef, selectedModel, selectedEffort,
  selectedThinking, catalog, chatDefaultModel, chatEffortRuntimes, sources, sourceRows, reloadSources, input, setInput, pendingAttachments,
  setPendingAttachments, setAttachError, setConvStats, setStopReady, stopReadyRef,
  loading, messagesLoading, baseMessages, loadConversation, rePin,
}: SendPipelineArgs) {
  // The one send path: handleSend feeds it from the composer state; handleRetry
  // feeds it the reconstructed last user message. Same stream mechanics either way.
  // Composer clearing lives in handleSend, NOT here — a retry sends transcript-sourced
  // text and must never destroy a draft the user is typing.
  const sendMessage = useCallback((text: string, atts: PendingAttachment[], retry = false) => {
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
      convKey = mintProvisionalKey()
      provisionalKeyRef.current = convKey
    }

    // clientKey: stable React identity for the session (see Message.clientKey)
    // — the provisional→real re-key must not remount this turn's subtree.
    // A retry answers the user bubble already on screen: it adds only the answer's.
    const optimistic: Message[] = [
      ...(retry ? [] : [{ role: 'user', content: text, clientKey: mintClientKey(), attachments: optimisticAttachments.length ? optimisticAttachments : undefined } as Message]),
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
    const sentModel = selectedModel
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
      attachments: outgoing,
      // Absent until someone narrows this conversation — an untouched chat consults every
      // source the project has, not the set that existed when it started.
      sources,
      optimistic,
      retry,
      // Seed the buffer with the history currently on screen so a new turn never hides it.
      priorMessages: baseMessages,
      onError: (said) => {
        refreshConversations()
        // The send was refused for a connection that stopped being this person's to use: read
        // the list again, so its tick drops, and say which one in the failed turn's card.
        if (!sources?.length || !closedRefusal(said)) return
        const before = sourceRows ?? []
        return reloadSources().then(after => (after ? refusedLine(sources, before, after) : ''))
      },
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
  }, [conversationId, selectedModel, isLocal,
      catalog, chatDefaultModel, chatEffortRuntimes, selectedEffort, selectedThinking, sources, sourceRows, reloadSources, startChatStream, baseMessages,
      refreshConversations, loadConversation, scope])

  const queuedSendRef = useRef<QueuedSend | null>(null)
  const handleSend = () => {
    // A teammate's shared chat is read, never continued — this guards the Enter-key path.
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
  readOnly: boolean
  isRecording: boolean
  isTranscribing: boolean
  loading: boolean
  messagesLoading: boolean
  displayMessages: Message[]
  sendMessage: (text: string, atts: PendingAttachment[], retry?: boolean) => void
}

function useMessageActions({
  readOnly, isRecording, isTranscribing, loading, messagesLoading, displayMessages, sendMessage,
}: MessageActionsArgs) {
  // Retry payload for a turn that ended in role=error: the last user message's text,
  // but ONLY when it is reconstructable. Attachments can't be rebuilt from serve-route
  // URLs (the outgoing base64 was consumed on the original send), so a turn with
  // attachments renders the card without the button — never a dead button.
  const retryText = useMemo(() => {
    const last = displayMessages[displayMessages.length - 1]
    if (!last || last.role !== 'error') return null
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
    sendMessage(retryText.trim(), [], true)
  }, [readOnly, loading, messagesLoading, isRecording, isTranscribing, retryText, sendMessage])

  return { retryText, handleRetry }
}

export { useAttachments, useSendPipeline, useMessageActions }
