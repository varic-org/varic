// ChatTab — the composed shell. The transcript ladder and the element tree are plain
// render functions (transcript.tsx, shell.tsx), not components: the transcript holds live
// streaming state, and a TurnTrace instance has to survive the streaming -> done flip.

import { useCallback, useEffect, useMemo, useRef } from 'react'
import { devtoolsService } from '../../../services'
import { scopeKey } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'
import { useChatState, useStartingPick } from './chatState'
import { useChatLifecycle, useStickToBottom, useStreamBinding } from './lifecycle'
import { useChatModels, useSendingRow } from './modelState'
import { useConversationActions } from './conversationActions'
import { useChatSources } from './sourcesState'
import { useAttachments, useMessageActions, useSendPipeline } from './sendPipeline'
import { renderMessages } from './transcript'
import { renderChat } from './shell'
import { sourceLabels } from '../../../utils/keyLookup'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import type { MicProps } from './types'

// ─── Main ─────────────────────────────────────────────────────────────────────

export default function ChatTab({
  projectId,
  scope,
  workspaceId,
  isLocal,
  isRecording,
  micError,
  setMicError,
  isTranscribing,
  committedTextRef,
  handleToggleRecording,
  chatSetInputRef,
  onActiveConversationChange,
  getBuffer,
  findActiveBufferKey,
  dismissBuffer,
  startChatStream,
  stopChatStream,
  conversations,
  conversationsFor,
  conversationsLoading,
  onConversationsChange,
  refreshConversations,
  onPinConversation,
  openConversationId,
  onOpenConversationConsumed,
  newChatToken = 0,
  onNewChat,
  lastRekey = null,
  onOpenIntegrations,
  boxOffline = null,
}: MicProps) {
  const {
    messages, setMessages, messagesLoading, setMessagesLoading, loadError, setLoadError,
    conversationId, setConversationId,
    selectedModel, setSelectedModel, dropPick, droppedModel, pickModel, startOnModel, selectedEffort, setSelectedEffort,
    selectedThinking, setSelectedThinking,
    catalog, setCatalog, chatDefaultModel, setChatDefaultModel,
    connectedProviders, setConnectedProviders, input, setInput,
    renameError, setRenameError,
    deleteError, setDeleteError, convStats, setConvStats,
    scrollRef, messagesContainerRef, provisionalKeyRef, stopReadyRef,
    liveBlobUrlsRef, shouldAutoScroll, setShouldAutoScroll, forceRender,
    isFocused, setIsFocused, stopReady, setStopReady,
    micHovered, setMicHovered, sendHovered, setSendHovered, sendActive, setSendActive,
    pendingAttachments, setPendingAttachments, attachError, setAttachError,
    dropActive, setDropActive,
  } = useChatState({ projectId, workspaceId, chatSetInputRef })

  // A teammate's SHARED chat is read here, never continued — the composer gives way
  // to a strip that offers a copy of one's own. Everything below reads `readOnly`.
  const activeSummary = conversations.find(c => c.id === conversationId)
  useStartingPick({ conversations, listedHere: conversationsFor !== null && scopeKey(conversationsFor) === scopeKey(scope),
    projectId, workspaceId, selectedModel, conversationId, pickModel })
  const sharedBy = activeSummary?.mine === false ? (activeSummary.author || 'a teammate') : null
  const readOnly = sharedBy !== null

  // ── Reconciliation: buffer (live parent-owned stream) vs local server-loaded state ──
  // The active buffer key is the real conversationId, or a provisional key while a
  // brand-new conversation's first turn is still in flight. The buffer WINS whenever it
  // has messages or is still loading; otherwise the server-loaded `messages` render.
  const activeConvKey = conversationId ?? provisionalKeyRef.current
  // Lift the active conversation key to the parent. Fires on select / new / load / seed /
  // done-frame re-key — every point conversationId or the provisional key changes.
  // A fresh mount's initial null is NOT lifted (the tab hasn't adopted its conversation
  // yet); nulls propagate again once a real key has been lifted.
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
  // Displayed list: the live buffer's messages, else the server-loaded set.
  const displayMessages = bufferWins && buffer ? buffer.messages : messages

  const { scrollToBottom, handleMessagesScroll, rePin } = useStickToBottom({
    messagesContainerRef, setShouldAutoScroll, displayMessages, loading, streamingProgress,
  })

  const { composerLocked } = useChatLifecycle({
    displayMessages, liveBlobUrlsRef, buffer, readOnly, loading, messagesContainerRef,
    stopReadyRef, setStopReady, scope,
    provisionalKeyRef, setConversationId, setMessages, setMessagesLoading, setLoadError, setConvStats,
  })

  const sendingRow = useSendingRow({ selectedModel, chatDefaultModel, catalog })

  useStreamBinding({
    scope, conversationId, provisionalKeyRef, findActiveBufferKey, forceRender,
    setConversationId, lastRekey, refreshConversations,
  })

  const { chatRunnableRuntimes, chatEffortRuntimes, noAI, aiState, connectProvider, keySources } = useChatModels({
    projectId, workspaceId, setCatalog, setChatDefaultModel, setConnectedProviders,
    selectedModel, setSelectedModel, catalog, connectedProviders, chatDefaultModel,
    dropPick, droppedModel,
  })
  // Grouped by whose key pays.
  const providerSources = useMemo(
    () => sourceLabels(keySources ?? {}, { hosted: !isAppBackendHost(), held: connectedProviders }),
    [keySources, connectedProviders])

  const {
    loadConversation, handleSelectConversation, handleNewChat, handleDeleteConversation,
    handleStop,
  } = useConversationActions({
    scope, readOnly, conversations, onConversationsChange, getBuffer,
    dismissBuffer, stopChatStream, openConversationId, onOpenConversationConsumed,
    newChatToken, rePin,
    activeConvKey, conversationId, setConversationId, provisionalKeyRef, setMessages,
    setMessagesLoading, setLoadError, setSelectedModel: startOnModel, setSelectedEffort,
    setSelectedThinking, setConvStats, setDeleteError, stopReadyRef,
    setStopReady, refreshConversations,
  })

  // The project's sources and this conversation's narrowing of them. Its own loader, the
  // same shape as useChatModels one hook up: a service call, local state, silent failure.
  const {
    sources: chatSourceRows, selected: selectedSources, setSelected: setSelectedSources,
    sentSources, reload: reloadSources,
  } = useChatSources({ scope, conversationId, conversations })

  const { addFiles, removeAttachment, attachPolicy } = useAttachments({
    setAttachError, setPendingAttachments, pendingAttachments, sendingRow,
  })

  const { sendMessage, handleSend } = useSendPipeline({
    scope, isLocal, readOnly, isRecording, isTranscribing,
    startChatStream, refreshConversations,
    conversationId, setConversationId, provisionalKeyRef, selectedModel, selectedEffort,
    selectedThinking, catalog, chatDefaultModel, chatEffortRuntimes, sources: sentSources, sourceRows: chatSourceRows, reloadSources, input, setInput, pendingAttachments,
    setPendingAttachments, setAttachError, setConvStats, setStopReady, stopReadyRef,
    loading, messagesLoading, baseMessages: displayMessages, loadConversation, rePin,
  })

  const { retryText, handleRetry } = useMessageActions({
    readOnly, isRecording, isTranscribing, loading, messagesLoading, displayMessages, sendMessage,
  })

  // Memoize rendered messages so typing in the input box doesn't re-render the whole list.
  // Renders the reconciled list (buffer if a live stream is winning, else server-loaded),
  // so a stream in flight keeps painting deltas after this ChatTab remounts.
  const renderedMessages = useMemo(() => renderMessages({
    displayMessages, activeConvKey, loading, buffer, retryText, handleRetry,
  }), [displayMessages, loading, streamingProgress, buffer, activeConvKey, retryText, handleRetry])

  // Copy a teammate's shared chat into a new private one, and open it.
  const handleCopyShared = useCallback(() => {
    if (!conversationId || workspaceId === null) return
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
    conversations, conversationId, scope, workspaceId, readOnly,
    sharedBy, handleCopyShared,
    handleSelectConversation, handleNewChat, onNewChat, onConversationsChange, setRenameError,
    handleDeleteConversation, onPinConversation, messagesContainerRef,
    handleMessagesScroll, displayMessages, loadError, loadConversation, messagesLoading,
    conversationsLoading,
    onOpenIntegrations, boxOffline,
    // The typing hints belong to the empty screen alone — see composerArgs.chatEmpty.
    chatEmpty: displayMessages.length === 0,
    chatSources: chatSourceRows, selectedSources, setSelectedSources,
    renderedMessages,
    scrollRef, shouldAutoScroll, rePin, scrollToBottom,
    loading, toolStatus, composerLocked, micError, setMicError, selectedModel,
    setSelectedModel: pickModel, selectedEffort, setSelectedEffort, selectedThinking,
    setSelectedThinking, catalog, chatDefaultModel, connectedProviders, connectProvider,
    chatRunnableRuntimes, chatEffortRuntimes, noAI, aiState, providerSources, isLocal, convStats, isFocused, setIsFocused, input, setInput,
    isRecording, isTranscribing, committedTextRef, handleSend, handleToggleRecording,
    micHovered, setMicHovered, stopReady,
    handleStop, sendHovered, setSendHovered, sendActive, setSendActive, pendingAttachments,
    addFiles, removeAttachment, attachError, setAttachError, attachPolicy, dropActive,
    setDropActive,
    renameError, deleteError, setDeleteError,
  })
}
