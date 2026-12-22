// The chat element the shell composes. A plain function returning the element, not a
// component, so no boundary appears between the shell and ChatTab.

import ChatTab from './ChatTab'
import type { ChatTabArgs } from './shellTypes'

function renderChatTab({
  projectId, chatScope, workspaceId,
  conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations, handlePinConversation,
  pendingOpenConv, setPendingOpenConv, newChatToken, requestNewChat, lastRekey, isLocal, isRecording, micError,
  setMicError, isTranscribing, committedTextRef, handleToggleRecording, chatSetInputRef,
  setActiveConvKey, getBuffer, findActiveBufferKey, dismissBuffer, startChatStream,
  stopChatStream, onOpenIntegrations, boxOffline,
}: ChatTabArgs) {
  // No chat until it is known whose chats these are.
  if (chatScope === null) return null
  return (
    <ChatTab
      projectId={projectId}
      scope={chatScope}
      workspaceId={workspaceId}
      conversations={conversations}
      conversationsFor={conversationsFor}
      conversationsLoading={conversationsLoading}
      onConversationsChange={setConversations}
      refreshConversations={refreshConversations}
      onPinConversation={handlePinConversation}
      openConversationId={pendingOpenConv}
      onOpenConversationConsumed={() => setPendingOpenConv(null)}
      newChatToken={newChatToken}
      onNewChat={requestNewChat}
      lastRekey={lastRekey}
      isLocal={isLocal}
      isRecording={isRecording}
      micError={micError}
      setMicError={setMicError}
      isTranscribing={isTranscribing}
      committedTextRef={committedTextRef}
      handleToggleRecording={handleToggleRecording}
      chatSetInputRef={chatSetInputRef}
      onActiveConversationChange={setActiveConvKey}
      getBuffer={getBuffer}
      findActiveBufferKey={findActiveBufferKey}
      dismissBuffer={dismissBuffer}
      startChatStream={startChatStream}
      stopChatStream={stopChatStream}
      onOpenIntegrations={onOpenIntegrations}
      boxOffline={boxOffline}
    />
  )
}

export { renderChatTab }
