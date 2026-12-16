// Loading, selecting, creating and deleting a conversation, plus the three
// consume-once effects that drive them from the parent.
//
// One hook, called from the slot `loadConversation` occupied: the hooks inside run
// in the order the single-file component declared them (loadConversation, the
// open-conversation effect, the fresh-chat effect, the new-chat token ref+effect),
// so effect order is unchanged.
//
// Bodies are the pre-split code, unchanged.

import { useCallback, useEffect, useRef } from 'react'
import { devtoolsService } from '../../../services'
import type { CompactionPoint } from '../../../services/devtoolsService'
import { toClientMessages } from './messages'
import { PROJECT_DEFAULT_MODEL } from './modes'
import type { ChatState } from './chatState'
import type { Message, MicProps } from './types'
import type { ChatScope } from '../../../services/devtoolsService'
import { isWorkspaceScope } from '../../../services/devtoolsService'
import { hostedId } from './cloudSync'
import { importHosted, readHosted } from './useCloudSync'

interface ConversationActionsArgs {
  scope: ChatScope
  streamId: MicProps['streamId']
  readOnly: boolean
  conversations: MicProps['conversations']
  onConversationsChange: MicProps['onConversationsChange']
  getBuffer: MicProps['getBuffer']
  dismissBuffer: MicProps['dismissBuffer']
  stopChatStream: MicProps['stopChatStream']
  openConversationId: MicProps['openConversationId']
  onOpenConversationConsumed: MicProps['onOpenConversationConsumed']
  openFreshChat: boolean
  onOpenFreshChatConsumed: MicProps['onOpenFreshChatConsumed']
  newChatToken: number
  rePin: () => void
  activeConvKey: string | null
  conversationId: string | null
  setConversationId: ChatState['setConversationId']
  provisionalKeyRef: ChatState['provisionalKeyRef']
  setMessages: ChatState['setMessages']
  setMessagesLoading: ChatState['setMessagesLoading']
  setLoadError: ChatState['setLoadError']
  setSelectedModel: ChatState['setSelectedModel']
  setSelectedEffort: ChatState['setSelectedEffort']
  setSelectedThinking: ChatState['setSelectedThinking']
  setMode: ChatState['setMode']
  setConvStats: ChatState['setConvStats']
  setDeleteError: ChatState['setDeleteError']
  stopReadyRef: ChatState['stopReadyRef']
  setStopReady: ChatState['setStopReady']
  refreshConversations: MicProps['refreshConversations']
}

function useConversationActions({
  scope, streamId, readOnly, conversations, onConversationsChange, getBuffer,
  dismissBuffer, stopChatStream, openConversationId, onOpenConversationConsumed,
  openFreshChat, onOpenFreshChatConsumed, newChatToken, rePin,
  activeConvKey, conversationId, setConversationId, provisionalKeyRef, setMessages,
  setMessagesLoading, setLoadError, setSelectedModel, setSelectedEffort,
  setSelectedThinking, setMode, setConvStats, setDeleteError, stopReadyRef,
  setStopReady, refreshConversations,
}: ConversationActionsArgs) {
  const loadConversation = useCallback((id: string) => {
    setConversationId(id)
    // The ring and Compress now must never show or act on the chat left behind.
    setConvStats(s => ({ ...s, context: null }))
    provisionalKeyRef.current = null
    // A still-streaming buffer for this conversation is the source of truth — never fire a
    // server load that could land late and clobber the live deltas. Reconciliation renders
    // the buffer; when it finishes we reload (via onDone) and evict it below.
    const live = getBuffer(id)
    if (live && live.loading) { setMessagesLoading(false); setLoadError(null); return }
    setMessages([])
    setMessagesLoading(true)
    setLoadError(null)
    devtoolsService.getConversationMessages(id, scope)
      .then(({ compaction_log, messages, total_input_tokens, total_output_tokens, total_tokens_used, total_cost_usd, context }) => {
        const dividerMap = new Map<string, string>(
          (compaction_log as CompactionPoint[]).map(c => [c.through_id, c.summary])
        )
        const loaded: Message[] = []
        for (const m of messages) {
          loaded.push(...toClientMessages(m))
          const summary = dividerMap.get(m.id)
          if (summary) loaded.push({ role: 'compact', content: summary })
        }
        setMessages(loaded)
        setConvStats({ tokens: total_tokens_used, input: total_input_tokens, output: total_output_tokens, cost: total_cost_usd, context })
        // Eviction: a finished buffer for this id has now been superseded by the server
        // load. Neutralize it (clear messages + draft) so it stops winning reconciliation
        // and the server stays authoritative; a still-active extract is left intact.
        const done = getBuffer(id)
        if (done && !done.loading && !done.extracting) { done.messages = []; done.ticketDraft = null; done.extractError = null }
      })
      .catch(() => { setLoadError('Couldn’t load this conversation. Please try again.') })
      .finally(() => setMessagesLoading(false))
  }, [scope, getBuffer])

  // Opened before its row was read (a link, the app's start): its model is shown when the row
  // arrives, once -- a model picked for it afterwards stays.
  const owedModel = useRef<string | null>(null)
  useEffect(() => {
    const conv = owedModel.current === conversationId ? conversations.find(c => c.id === conversationId) : undefined
    if (!conv) return
    owedModel.current = null
    setSelectedModel(conv.model)
  }, [conversations, conversationId])

  const handleSelectConversation = (id: string) => {
    // A plain conversation switch must NOT abort — leave the current conversation streaming
    // in the background (its buffer lives in the parent and keeps filling). We only change
    // which conversation THIS view shows; reconciliation renders that one's buffer or server.
    rePin()   // opening a conversation is navigation — land at its bottom, following
    // Every branch below opens another chat: the ring never shows or acts on this one meanwhile.
    setConvStats(s => ({ ...s, context: null }))
    // Initialise the model selector from the stored conversation
    const conv = conversations.find(c => c.id === id)
    // '' is the default, which the conversation follows turn by turn.
    if (conv) setSelectedModel(conv.model)
    owedModel.current = conv ? null : id
    // The desktop's landing chat (Addendum W): a hosted chat of one's own with no copy here is
    // taken in, then opened; a synced one opens at once and takes in what the hosted copy has
    // that this one lacks (by id, never by time). A teammate's shared chat is read where it is,
    // read-only (R560): never taken in, so never continued or synced.
    const cloudId = hostedId(id)
    if (isWorkspaceScope(scope) && cloudId && conv?.mine === false) {
      setConversationId(id)
      provisionalKeyRef.current = null
      setMessages([])
      setMessagesLoading(true)
      setLoadError(null)
      void readHosted(cloudId)
        .then(read => { if (!read) throw new Error(); setMessages(read.flatMap(toClientMessages)) })
        .catch(() => setLoadError('Couldn’t load this conversation. Please try again.'))
        .finally(() => setMessagesLoading(false))
      return
    }
    if (isWorkspaceScope(scope) && cloudId) {
      void importHosted(scope.workspaceId, { ...conv, id: cloudId })
        .then(local => { if (local) { refreshConversations(); loadConversation(local) } }, () => {})
      return
    }
    loadConversation(id)
    if (isWorkspaceScope(scope) && conv?.cloud_id) {
      void importHosted(scope.workspaceId, { ...conv, id: conv.cloud_id })
        .then(took => { if (took) loadConversation(id) }, () => {})
    }
  }

  const handleNewChat = () => {
    // Do NOT abort a running stream — the previous conversation keeps streaming in the
    // background. New chat just clears THIS view to a fresh, unbound state.
    // Dismiss this stream's finished/idle buffers so a later remount re-bind won't silently
    // re-open the conversation the user just left (a genuinely-live stream is left adoptable).
    dismissBuffer(streamId ?? null)
    rePin()
    setConversationId(null)
    provisionalKeyRef.current = null
    setMessages([])
    setMessagesLoading(false)
    setLoadError(null)
    setSelectedModel(PROJECT_DEFAULT_MODEL)
    setSelectedEffort(undefined)
    setSelectedThinking(false)
    setMode(null)
    setConvStats({ tokens: 0, input: 0, output: 0, cost: 0 })
  }

  const handleDeleteConversation = (id: string) => {
    devtoolsService.deleteConversation(id, scope)
      .then(() => {
        const remaining = conversations.filter(c => c.id !== id)
        onConversationsChange(remaining)
        // Explicit delete IS a reason to abort the in-flight stream for THIS conversation
        // (the target is gone) — and to drop its buffer so it can't render a dead stream.
        stopChatStream(id)
        const dead = getBuffer(id)
        if (dead) { dead.extractAbortController?.abort(); dead.messages = []; dead.ticketDraft = null; dead.extractError = null; dead.extracting = false }
        // If the deleted conversation was active, switch to next or reset
        if (conversationId === id) {
          rePin()
          if (remaining.length > 0) {
            loadConversation(remaining[0].id)
          } else {
            setConversationId(null)
            provisionalKeyRef.current = null
            setMessages([])
            setMessagesLoading(false)
            setLoadError(null)
          }
        }
      })
      .catch(() => {
        setDeleteError('Failed to delete conversation. Please try again.')
      })
  }

  // Open a specific conversation on request (Home card / pinned chip / chat pill ▾).
  // Consumed once; the parent clears its pending state via the callback.
  useEffect(() => {
    if (!openConversationId) return
    handleSelectConversation(openConversationId)
    onOpenConversationConsumed?.()
  }, [openConversationId])  // fires once per requested id; handlers are stable enough by design

  // Fresh-chat request from a Home card (F5): consume-once, AFTER the rebind effect —
  // declaration order guarantees this runs later in the same commit, so it overrides
  // any conversation the remount re-bind just adopted.
  useEffect(() => {
    if (!openFreshChat) return
    if (!readOnly) handleNewChat()
    onOpenFreshChatConsumed?.()
  }, [openFreshChat, readOnly])  // consume-once; handleNewChat only resets local view state

  // "＋ New chat" from the room bar (button or pill-menu item) — token bump per click.
  const lastNewChatTokenRef = useRef(newChatToken)
  useEffect(() => {
    if (newChatToken === lastNewChatTokenRef.current) return
    lastNewChatTokenRef.current = newChatToken
    if (!readOnly) handleNewChat()
  }, [newChatToken, readOnly])  // token-triggered; handleNewChat only resets local view state

  // The second click of a double-click on Send lands on Stop, which replaced it: not a stop.
  const handleStop = (e: { detail: number }) => {
    if (e.detail > 1 || !stopReadyRef.current) return
    stopReadyRef.current = false
    setStopReady(false)
    // Target the parent-owned controller for THIS view's conversation, so a remounted
    // ChatTab still stops the correct live request (there is no local abortRef anymore).
    if (activeConvKey) stopChatStream(activeConvKey)
    refreshConversations()
  }

  return {
    loadConversation, handleSelectConversation, handleNewChat, handleDeleteConversation,
    handleStop,
  }
}

export { useConversationActions }
