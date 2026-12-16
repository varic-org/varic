// ChatTab — the composed shell.
//
// The single-file version was 1,958 lines and two declarations. It is now this shell
// plus nine siblings in the directory that already held ChatTab's sub-components, the
// shape SettingsTab and DevToolsPage use. Every call site keeps saying
// `from './ChatTab'`, which now resolves to this file.
//
// HOOK ORDER IS EFFECT ORDER, so it is preserved exactly: each use* below sits at the
// position its first hook occupied in the single-file component, which is why the data
// layer is nine small hooks rather than one merged one. The blocks that could not move
// without reordering — the reconciliation between the parent-owned buffer and the
// server-loaded messages, and the conversation-key lift it feeds — stayed here.
//
// No new component boundary: the transcript ladder and the element tree became plain
// render functions (transcript.tsx, shell.tsx), not components, so React reconciles
// them identically. That matters more than usual here, because the transcript holds
// live streaming state — a TurnTrace instance has to survive the streaming -> done flip.

import { useCallback, useEffect, useMemo, useRef } from 'react'
import { devtoolsService } from '../../../services'
import { scopeKey } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'
import { useChatState, useStartingPick } from './chatState'
import { useChatLifecycle, useStickToBottom, useStreamBinding } from './lifecycle'
import { useChatModels, useModeRoster } from './modelState'
import { useConversationActions } from './conversationActions'
import { useChatSources } from './sourcesState'
import { useAttachments, useMessageActions, useSendPipeline } from './sendPipeline'
import { renderMessages } from './transcript'
import { renderChat } from './shell'
import { hostedId } from './cloudSync'
import { copyHosted } from './useCloudSync'
import { sourceKey, sourceLabels, teamNote, withTeam } from '../../../utils/keyLookup'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import type { Message, MicProps } from './types'

// ─── Main ─────────────────────────────────────────────────────────────────────

export default function ChatTab({
  projectId,
  scope,
  workspaceId,
  streamId,
  readOnly: streamReadOnly = false,
  isLocal,
  isRecording,
  micError,
  setMicError,
  isTranscribing,
  committedTextRef,
  handleToggleRecording,
  chatSetInputRef,
  onOpenStream,
  seedConversationId,
  onActiveConversationChange,
  getBuffer,
  findActiveBufferKey,
  bumpBuffer,
  dismissBuffer,
  startChatStream,
  startExtract,
  stopChatStream,
  conversations,
  conversationsFor,
  conversationsLoading,
  onConversationsChange,
  refreshConversations,
  onPinConversation,
  panelHidden = false,
  openConversationId,
  onOpenConversationConsumed,
  openFreshChat = false,
  onOpenFreshChatConsumed,
  newChatToken = 0,
  onNewChat,
  lastRekey = null,
  onOpenPlan,
  plansBuilt,
  reviewsBuilt,
  buildingPlan,
  onTicketsCreated,
  onOpenIntegrations,
  boxOffline = null,
}: MicProps) {
  const {
    messages, setMessages, messagesLoading, setMessagesLoading, loadError, setLoadError,
    conversationId, setConversationId, seedConvIdRef,
    selectedModel, setSelectedModel, dropPick, droppedModel, pickModel, startOnModel, selectedEffort, setSelectedEffort,
    selectedThinking, setSelectedThinking, mode, setMode,
    catalog, setCatalog, chatDefaultModel, setChatDefaultModel,
    connectedProviders, setConnectedProviders, input, setInput,
    councilLoading, setCouncilLoading, renameError, setRenameError,
    deleteError, setDeleteError, convStats, setConvStats,
    scrollRef, messagesContainerRef, provisionalKeyRef, stopReadyRef,
    liveBlobUrlsRef, shouldAutoScroll, setShouldAutoScroll, forceRender,
    isFocused, setIsFocused, stopReady, setStopReady,
    micHovered, setMicHovered, sendHovered, setSendHovered, sendActive, setSendActive,
    pendingAttachments, setPendingAttachments, attachError, setAttachError,
    dropActive, setDropActive,
  } = useChatState({ projectId, workspaceId, seedConversationId, chatSetInputRef })

  // R560: a teammate's SHARED chat is read here, never continued — the composer gives way
  // to a strip that offers a copy of one's own. Everything below reads `readOnly`.
  const activeSummary = conversations.find(c => c.id === conversationId)
  useStartingPick({ conversations, listedHere: conversationsFor !== null && scopeKey(conversationsFor) === scopeKey(scope),
    projectId, workspaceId, selectedModel, conversationId, pickModel })
  const sharedBy = activeSummary?.mine === false ? (activeSummary.author || 'a teammate') : null
  const readOnly = streamReadOnly || sharedBy !== null

  // ── Reconciliation: buffer (live parent-owned stream) vs local server-loaded state ──
  // The active buffer key is the real conversationId, or a provisional key while a
  // brand-new conversation's first turn is still in flight. The buffer WINS whenever it
  // has messages or is still loading; otherwise the server-loaded `messages` render.
  const activeConvKey = conversationId ?? provisionalKeyRef.current
  // Lift the active conversation key so the parent can bind the UX preview to THIS chat
  // (re-keyed from lane → conversation). Fires on select / new / load / seed / done-frame
  // re-key — every point conversationId or the provisional key changes.
  // A fresh mount's initial null is NOT lifted (the tab hasn't adopted its conversation
  // yet — lifting it would collapse the preview split and remount-loop); nulls propagate
  // again once a real key has been lifted (e.g. New Chat resetting the conversation).
  const hasLiftedRef = useRef(false)
  useEffect(() => {
    if (!hasLiftedRef.current && activeConvKey === null) return
    hasLiftedRef.current = true
    onActiveConversationChange?.(activeConvKey)
  }, [activeConvKey, onActiveConversationChange])
  const buffer = activeConvKey ? getBuffer(activeConvKey) : undefined
  const bufferWins = !!buffer && (buffer.loading || buffer.messages.length > 0)
  const loading = buffer?.loading ?? false
  const toolStatus = buffer?.toolStatus ?? null
  const streamingProgress = buffer?.streamingProgress ?? 0
  const extracting = buffer?.extracting ?? false
  // Displayed list: the live buffer's messages, else the server-loaded set; a pending
  // extract draft (parked in the buffer) is appended as a synthetic ticket-draft bubble.
  const baseMessages = bufferWins && buffer ? buffer.messages : messages
  const withDraft: Message[] = (buffer?.ticketDraft && buffer.ticketDraft.length)
    ? [...baseMessages, { role: 'ticket-draft' as const, content: '', payload: buffer.ticketDraft }]
    : baseMessages
  const displayMessages: Message[] = buffer?.extractError
    ? [...withDraft, { role: 'error' as const, content: buffer.extractError, fromExtract: true }]
    : withDraft

  const { scrollToBottom, handleMessagesScroll, rePin } = useStickToBottom({
    messagesContainerRef, setShouldAutoScroll, displayMessages, loading, streamingProgress,
  })

  const { composerLocked } = useChatLifecycle({
    displayMessages, liveBlobUrlsRef, buffer, readOnly, loading, messagesContainerRef,
    stopReadyRef, setStopReady, scope, streamId, seedConvIdRef,
    provisionalKeyRef, setConversationId, setMessages, setMessagesLoading, setLoadError, setConvStats,
  })

  const { modeChips, sendingRow, isGeneral } = useModeRoster({
    selectedModel, chatDefaultModel, catalog, streamId, mode, setMode,
  })

  useStreamBinding({
    scope, streamId, conversationId, provisionalKeyRef, findActiveBufferKey, forceRender,
    setConversationId, lastRekey, refreshConversations,
  })

  const { chatRunnableRuntimes, chatEffortRuntimes, noAI, connectProvider, keySources, teamOnline } = useChatModels({
    projectId, workspaceId, setCatalog, setChatDefaultModel, setConnectedProviders,
    selectedModel, setSelectedModel, catalog, connectedProviders, chatDefaultModel,
    dropPick, droppedModel,
  })
  // The note names what this send really spends: the team's server only for a row it serves.
  const teamKeyNote = teamNote(sendingRow ? keySources.sources?.[sourceKey(sendingRow)] : undefined, keySources.ws, sendingRow?.source === 'team')
  // Grouped by whose key pays; the team's spend through Varic and count as connected here.
  const providerSources = useMemo(
    () => sourceLabels(keySources.sources ?? {}, keySources.ws, teamOnline, { hosted: !isAppBackendHost(), held: connectedProviders }),
    [keySources, teamOnline, connectedProviders])
  const sendable = useMemo(() => withTeam(connectedProviders, keySources.sources), [connectedProviders, keySources])

  const {
    loadConversation, handleSelectConversation, handleNewChat, handleDeleteConversation,
    handleStop,
  } = useConversationActions({
    scope, streamId, readOnly, conversations, onConversationsChange, getBuffer,
    dismissBuffer, stopChatStream, openConversationId, onOpenConversationConsumed,
    openFreshChat, onOpenFreshChatConsumed, newChatToken, rePin,
    activeConvKey, conversationId, setConversationId, provisionalKeyRef, setMessages,
    setMessagesLoading, setLoadError, setSelectedModel: startOnModel, setSelectedEffort,
    setSelectedThinking, setMode, setConvStats, setDeleteError, stopReadyRef,
    setStopReady, refreshConversations,
  })

  // The project's sources and this conversation's narrowing of them. Its own loader, the
  // same shape as useChatModels one hook up: a service call, local state, silent failure.
  const {
    sources: chatSourceRows, selected: selectedSources, setSelected: setSelectedSources,
    sentSources, unreached: sourcesUnreached, retryProjects: retrySources,
  } = useChatSources({ scope, conversationId, conversations })

  const { addFiles, removeAttachment, attachPolicy } = useAttachments({
    setAttachError, setPendingAttachments, pendingAttachments, sendingRow,
  })

  const { sendMessage, handleSend } = useSendPipeline({
    scope, streamId, isLocal, readOnly, isRecording, isTranscribing,
    startChatStream, refreshConversations,
    conversationId, setConversationId, provisionalKeyRef, selectedModel, selectedEffort,
    selectedThinking, catalog, chatDefaultModel, chatEffortRuntimes, mode, sources: sentSources, input, setInput, pendingAttachments,
    setPendingAttachments, setAttachError, setConvStats, setStopReady, stopReadyRef,
    loading, messagesLoading, baseMessages, loadConversation, rePin,
  })

  const {
    handleSubmitAnswers, retryText, handleRetry, handleExtractTickets,
    handleDraftFixTickets, handleInvokeDevConsul, handleTicketsDraftCreated,
    handleToggleHighlight,
  } = useMessageActions({
    projectId, streamId, readOnly, isRecording, isTranscribing,
    loading, messagesLoading, extracting, displayMessages, conversationId, activeConvKey,
    bufferWins, getBuffer, bumpBuffer, startExtract, onTicketsCreated, refreshConversations,
    councilLoading, setCouncilLoading, setMessages, sendMessage, rePin,
  })

  // The composer's Extract tickets button reads the LATEST finished reply: a reply still
  // streaming has nothing to extract yet. A draft or created tickets after it mean this
  // exchange was already extracted; an unbuilt plan on it is opened instead, so its tickets
  // come from the plan the person reviewed and not from the whole conversation.
  let lastReply = -1
  displayMessages.forEach((m, i) => {
    // A stopped turn leaves an empty assistant row: that is no reply to extract from.
    if (m.role === 'assistant' && !(loading && i === displayMessages.length - 1)
      && m.content?.trim() && !m.trace?.stopped) lastReply = i
  })
  const hasExchange = lastReply >= 0
  const alreadyExtracted = hasExchange
    && displayMessages.slice(lastReply + 1).some(m => m.role === 'ticket-draft' || m.role === 'success')
  const replyPlan = hasExchange ? displayMessages[lastReply].plan : undefined
  const opensPlan = !!(replyPlan && conversationId && onOpenPlan && !plansBuilt?.get(replyPlan.id)?.length)
  const extractOrOpenPlan = opensPlan && replyPlan && conversationId && onOpenPlan
    ? () => onOpenPlan({ planId: replyPlan.id, title: replyPlan.title, conversationId })
    : handleExtractTickets

  // Memoize rendered messages so typing in the input box doesn't re-render the whole list.
  // Renders the reconciled list (buffer if a live stream is winning, else server-loaded),
  // so a stream in flight keeps painting deltas after this ChatTab remounts.
  const renderedMessages = useMemo(() => renderMessages({
    displayMessages, activeConvKey, onOpenStream, conversationId, projectId, buildingPlan,
    handleTicketsDraftCreated, handleToggleHighlight, loading, buffer, retryText,
    handleRetry, plansBuilt, onOpenPlan, reviewsBuilt, extracting, readOnly,
    messagesLoading, handleDraftFixTickets, handleSubmitAnswers,
  }), [displayMessages, loading, streamingProgress, buffer, activeConvKey, conversationId, projectId, handleToggleHighlight, handleTicketsDraftCreated, onOpenStream, onOpenPlan, plansBuilt, reviewsBuilt, buildingPlan, retryText, handleRetry,
      handleDraftFixTickets, extracting,
      // The questions block's send gate is computed inline from these — a stale
      // memo would leave a pressable Send on a surface that just went read-only.
      handleSubmitAnswers, readOnly, messagesLoading])

  // Copy a teammate's shared chat into a new private one, and open it. On the desktop the shared
  // chat is hosted's (`cloud:<id>`): hosted copies it, and the copy is taken in here.
  const handleCopyShared = useCallback(() => {
    if (!conversationId || workspaceId === null) return
    const cloudId = hostedId(conversationId)
    if (cloudId) {
      copyHosted(workspaceId, cloudId)
        .then(local => { refreshConversations(); loadConversation(local) })
        .catch((e: Error) => setLoadError(e.message))
      return
    }
    devtoolsService.copyConversation(conversationId, workspaceId)
      .then(copy => {
        onConversationsChange([copy, ...conversations])
        handleSelectConversation(copy.id)
        refreshConversations()
      })
      .catch(e => setLoadError(extractError(e, 'Couldn’t copy this chat. Try again.')))
  }, [conversationId, workspaceId, conversations, onConversationsChange, handleSelectConversation,
      loadConversation, refreshConversations, setLoadError])

  return renderChat({
    panelHidden, conversations, conversationId, scope, workspaceId, readOnly, streamReadOnly,
    sharedBy, handleCopyShared,
    handleSelectConversation, handleNewChat, onNewChat, onConversationsChange, setRenameError,
    handleDeleteConversation, onPinConversation, messagesContainerRef,
    handleMessagesScroll, displayMessages, loadError, loadConversation, messagesLoading,
    conversationsLoading,
    modeChips, mode, setMode, isGeneral, onOpenIntegrations, boxOffline,
    // The typing hints belong to the empty screen alone — see composerArgs.chatEmpty.
    chatEmpty: displayMessages.length === 0,
    chatSources: chatSourceRows, selectedSources, setSelectedSources, sourcesUnreached, retrySources,
    renderedMessages,
    scrollRef, shouldAutoScroll, rePin, scrollToBottom,
    loading, councilLoading,
    extracting, toolStatus, composerLocked, micError, setMicError, selectedModel,
    setSelectedModel: pickModel, selectedEffort, setSelectedEffort, selectedThinking,
    setSelectedThinking, catalog, chatDefaultModel, connectedProviders: sendable, connectProvider,
    chatRunnableRuntimes, chatEffortRuntimes, noAI, teamKeyNote, providerSources, isLocal, convStats, isFocused, setIsFocused, input, setInput,
    isRecording, isTranscribing, committedTextRef, handleSend, handleToggleRecording,
    micHovered, setMicHovered, handleInvokeDevConsul, handleExtractTickets: extractOrOpenPlan,
    hasExchange, alreadyExtracted, opensPlan, stopReady,
    handleStop, sendHovered, setSendHovered, sendActive, setSendActive, pendingAttachments,
    addFiles, removeAttachment, attachError, setAttachError, attachPolicy, dropActive,
    setDropActive,
    renameError, deleteError, setDeleteError,
  })
}
