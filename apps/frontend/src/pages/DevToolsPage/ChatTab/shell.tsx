// ChatTab's element tree.
//
// A plain FUNCTION returning the very tree the single-file version built inline —
// NOT a component — so React reconciles it exactly as before and no new boundary
// appears between ChatTab and the live composer/transcript underneath it.
//
// The body below is the pre-split code, unchanged, down to the `return (`.

import { Box, Button, Flex, Text } from '@varic/ui'
import { ArrowDown, Sparkles, TriangleAlert, X } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import { ChatEmptyState } from './EmptyState'
import { Composer } from './Composer'
import { unpricedTurns } from './messages'
import { ID_NAMESPACES } from '../../../providers/registry'
import { ConversationSidebar } from './ConversationSidebar'
import { TranscriptSkeleton } from './ChatSkeletons'
import { ReadOnlyStrip } from './ReadOnlyStrip'
import { BoxOfflineNotice } from './BoxOfflineNotice'
import type { ChatShellArgs } from './viewArgs'
import { isWorkspaceScope } from '../../../services/devtoolsService'

function renderChat({
  panelHidden, conversations, conversationId, scope, workspaceId, readOnly, streamReadOnly,
  sharedBy, handleCopyShared,
  handleSelectConversation, handleNewChat, onNewChat, onConversationsChange, setRenameError,
  handleDeleteConversation, onPinConversation, messagesContainerRef,
  handleMessagesScroll, displayMessages, loadError, loadConversation, messagesLoading,
  conversationsLoading,
  modeChips, mode, setMode, isGeneral, chatEmpty, onOpenIntegrations, boxOffline,
  chatSources, selectedSources, setSelectedSources,
  renderedMessages, scrollRef, shouldAutoScroll, rePin, scrollToBottom,
  loading, councilLoading,
  extracting, toolStatus, composerLocked, micError, setMicError, selectedModel,
  setSelectedModel, selectedEffort, setSelectedEffort, selectedThinking,
  setSelectedThinking, catalog, chatDefaultModel, connectedProviders, connectProvider,
  chatRunnableRuntimes, chatEffortRuntimes, noAI, aiState, providerSources, isLocal, convStats, isFocused, setIsFocused, input, setInput,
  isRecording, isTranscribing, committedTextRef, handleSend, handleToggleRecording,
  micHovered, setMicHovered, handleInvokeDevConsul, handleExtractTickets, hasExchange,
  alreadyExtracted, opensPlan, stopReady,
  handleStop, sendHovered, setSendHovered, sendActive, setSendActive, pendingAttachments,
  addFiles, removeAttachment, attachError, setAttachError, attachPolicy, dropActive,
  setDropActive,
  renameError, deleteError, setDeleteError,
}: ChatShellArgs) {
  // The workspace's own chat with nothing said yet: its blank screen is the start page.
  const start = isGeneral && isWorkspaceScope(scope) && conversationId === null && chatEmpty && !readOnly
  return (
    <Flex h="100%">
      {/* Adaptive chat panel — hides when a right pane (or the board) owns the width; the
          room bar's chat pill ▾ carries the same list then (no state loss). */}
      {!panelHidden && (
        <ConversationSidebar
          conversations={conversations}
          loading={conversationsLoading}
          activeId={conversationId}
          scope={scope}
          workspaceId={workspaceId}
          readOnly={streamReadOnly}
          onSelect={handleSelectConversation}
          onNew={onNewChat ?? handleNewChat}
          onConversationsChange={onConversationsChange}
          onRenameError={setRenameError}
          onDeleted={handleDeleteConversation}
          onPin={onPinConversation}
        />
      )}

      {/* Chat area */}
      <Flex direction="column" flex="1" minW={0}>
        {boxOffline && (
          <BoxOfflineNotice sourceNames={(chatSources ?? []).map(s => s.name)} onChangeBox={boxOffline.onChangeBox} />
        )}
        {/* Messages. The transcript is a NAMED region: `log` + a label. It is what a screen
            reader needs to announce the running conversation, and it is also the only way a
            test can say "the transcript shows X" now that the sidebar renders the same text
            as a per-chat preview. Two R22/R23 gates went red on exactly that ambiguity (a
            bare `get_by_text('Older idea reply')` matched the sidebar row AND the message) —
            found by preflight during the review-sweep over PR #451. */}
        {(
        <Box
          ref={messagesContainerRef}
          role="log"
          aria-label="Conversation transcript"
          flex="1"
          overflowY="auto"
          px={{ base: '14px', md: '24px' }}
          py="20px"
          position="relative"
          onScroll={handleMessagesScroll}
          tabIndex={-1}
        >
          {/* The start page fills the pane, so it sits in the middle of it. */}
          <Box padding="2rem" mx="auto" minH="100%" {...(start ? { display: 'grid', gridTemplateRows: '1fr auto' } : {})}>
            {displayMessages.length === 0 && (
              <>
              {loadError ? (
                <Flex justify="flex-start" align="center" minH="100%">
                  <Box
                    role="alert"
                    bg="danger.subtle"
                    borderLeft="3px solid"
                    borderLeftColor="danger.solid"
                    borderRadius="8px"
                    px="12px"
                    py="10px"
                    maxW="80%"
                  >
                    <Flex align="center" gap="6px">
                      <Box as="span" display="inline-flex" color="danger.solid" flexShrink={0} aria-hidden="true">
                        <TriangleAlert size={14} />
                      </Box>
                      <Text textStyle="bodySmall" color="fg.default" lineHeight="1.55">{loadError}</Text>
                    </Flex>
                    {conversationId && (
                      <Button
                        variant="ghost"
                        onClick={() => loadConversation(conversationId)}
                        display="inline-flex"
                        h="auto"
                        minH="auto"
                        px="10px"
                        py="4px"
                        mt="8px"
                        fontSize="12px"
                        fontWeight={700}
                        color="danger.solid"
                        _hover={{ bg: 'bg.hover' }}
                      >
                        Retry
                      </Button>
                    )}
                  </Box>
                </Flex>
              ) : messagesLoading || (conversationsLoading && conversationId === null) ? (
                // A chat's messages are being read, or the list is (its latest chat is opened
                // when it lands): the shape of a conversation, never the empty screen first.
                <TranscriptSkeleton />
              ) : (
                <ChatEmptyState
                  readOnly={readOnly}
                  conversationId={conversationId}
                  isGeneral={isGeneral}
                  modeChips={modeChips}
                  mode={mode}
                  setMode={setMode}
                  ai={start ? aiState : 'unknown'}
                  onConnect={() => { void connectProvider.connectAny() }}
                />
              )}
              </>
            )}
            {renderedMessages}
            <div ref={scrollRef} />
            {!shouldAutoScroll && (
              <Button
                variant="plain"
                onClick={() => { rePin(); scrollToBottom() }}
                position="sticky"
                bottom="12px"
                display="flex"
                alignItems="center"
                justifyContent="center"
                w="28px"
                h="28px"
                borderRadius="50%"
                border={`1px solid ${colors.border}`}
                bg={colors.cardBg}
                color={colors.accent}
                cursor="pointer"
                fontSize="14px"
                ml="auto"
                boxShadow="0 2px 8px rgba(0,0,0,0.16)"
                flexShrink={0}
                title="Scroll to bottom"
                aria-label="Scroll to bottom"
              >
                <ArrowDown size={14} />
              </Button>
            )}
          </Box>
        </Box>
        )}

        {/* The working strip. Consul and extract are STREAM affordances, so their states
            cannot arise in General — and their sentences must not be rendered there even if
            a stale buffer carried one in. */}
        {(loading || ((councilLoading || extracting) && !isGeneral)) && (
          <Flex
            px={{ base: '14px', md: '24px' }}
            py="8px"
            borderTop={`1px solid ${colors.border}`}
            align="center"
            justify="center"
            bg={colors.cardBg}
          >
            <Flex w="100%" maxW="980px" align="center" gap="8px">
              <Sparkles size={14} color={colors.accent} />
              <Text fontFamily="body" fontSize="12px" color={colors.muted}>
                {loading ? (toolStatus || 'Agent is working') : councilLoading ? 'Consul is deliberating' : 'Extracting tickets'}
              </Text>
            </Flex>
          </Flex>
        )}

        {/* Input bar — swapped for the read-only strip once a shipped stream is idle */}
        {composerLocked ? (
          <ReadOnlyStrip sharedBy={sharedBy} onCopy={workspaceId !== null ? handleCopyShared : undefined} />
        ) : (
        <Composer
          pickerScope={isWorkspaceScope(scope) ? scope : { projectId: scope }}
          micError={micError}
          setMicError={setMicError}
          selectedModel={selectedModel}
          setSelectedModel={setSelectedModel}
          selectedEffort={selectedEffort}
          setSelectedEffort={setSelectedEffort}
          selectedThinking={selectedThinking}
          setSelectedThinking={setSelectedThinking}
          onWorkspace={isWorkspaceScope(scope)}
          catalog={catalog}
          chatDefaultModel={chatDefaultModel}
          noAI={noAI}
          startPage={start && aiState === 'none'}
          connectedProviders={connectedProviders}
          connect={connectProvider}
          runnableRuntimes={chatRunnableRuntimes}
          effortRuntimes={chatEffortRuntimes}
          providerSources={providerSources}
          isLocal={isLocal}
          loading={loading}
          conversationId={conversationId}
          scope={scope}
          onCompressed={loadConversation}
          convStats={{ ...convStats, unpriced: unpricedTurns(displayMessages, ID_NAMESPACES) }}
          isFocused={isFocused}
          setIsFocused={setIsFocused}
          input={input}
          setInput={setInput}
          isRecording={isRecording}
          isTranscribing={isTranscribing}
          committedTextRef={committedTextRef}
          handleSend={handleSend}
          handleToggleRecording={handleToggleRecording}
          micHovered={micHovered}
          setMicHovered={setMicHovered}
          isGeneral={isGeneral}
          chatEmpty={chatEmpty}
          onOpenIntegrations={onOpenIntegrations}
          councilLoading={councilLoading}
          handleInvokeDevConsul={handleInvokeDevConsul}
          extracting={extracting}
          handleExtractTickets={handleExtractTickets}
          hasExchange={hasExchange}
          alreadyExtracted={alreadyExtracted}
          opensPlan={opensPlan}
          stopReady={stopReady}
          handleStop={handleStop}
          sendHovered={sendHovered}
          setSendHovered={setSendHovered}
          sendActive={sendActive}
          setSendActive={setSendActive}
          showAttach={isLocal}
          attachPolicy={attachPolicy}
          attachments={pendingAttachments}
          onAddFiles={addFiles}
          onRemoveAttachment={removeAttachment}
          attachError={attachError}
          setAttachError={setAttachError}
          dropActive={dropActive}
          setDropActive={setDropActive}
          chatSources={chatSources}
          selectedSources={selectedSources}
          setSelectedSources={setSelectedSources}
          mode={mode}
          setMode={setMode}
          modeChips={modeChips}
        />
        )}
        {/* Mounted next to the composer that opens it, not inside it — a Modal that
            unmounts with the read-only strip would strand its pending promise. */}
        {connectProvider.dialog}
      </Flex>

      <style>{`
        @keyframes spin { to { transform: rotate(360deg); } }
        @keyframes streamCursor { 0%, 100% { opacity: 1; } 50% { opacity: 0; } }
        @keyframes micRipple {
          0%   { box-shadow: 0 0 0 0px color-mix(in srgb, var(--color-risk-off) 40%, transparent), 0 0 0 0px color-mix(in srgb, var(--color-risk-off) 20%, transparent); }
          60%  { box-shadow: 0 0 0 5px color-mix(in srgb, var(--color-risk-off) 13%, transparent), 0 0 0 10px transparent; }
          100% { box-shadow: 0 0 0 5px transparent, 0 0 0 10px transparent; }
        }
        @keyframes micWiggle {
          0%, 100% { transform: scale(1); }
          25%       { transform: scale(1.18) rotate(-6deg); }
          75%       { transform: scale(1.18) rotate(6deg); }
        }
        .msg-row:hover .msg-highlight-btn { opacity: 1 !important; }
      `}</style>

      {/* Rename error toast */}
      {renameError && (
        <Flex
          position="fixed"
          bottom="24px"
          right="24px"
          zIndex={9999}
          bg={colors.riskOffLight}
          border={`1px solid ${colors.riskOff}`}
          borderRadius="8px"
          px="14px"
          py="10px"
          align="center"
          gap="10px"
          boxShadow="0 4px 16px rgba(0,0,0,0.12)"
          maxW="340px"
        >
          <Text fontFamily="body" fontSize="13px" color={colors.riskOff} flex="1">
            {renameError}
          </Text>
          <Button
            variant="plain"
            onClick={() => setRenameError(null)}
            color={colors.riskOff}
            cursor="pointer"
            fontSize="14px"
            px="2px"
            flexShrink={0}
            aria-label="Dismiss error"
          >
            <X size={12} />
          </Button>
        </Flex>
      )}

      {/* Delete error toast */}
      {deleteError && (
        <Flex
          position="fixed"
          bottom={renameError ? '80px' : '24px'}
          right="24px"
          zIndex={9999}
          bg={colors.riskOffLight}
          border={`1px solid ${colors.riskOff}`}
          borderRadius="8px"
          px="14px"
          py="10px"
          align="center"
          gap="10px"
          boxShadow="0 4px 16px rgba(0,0,0,0.12)"
          maxW="340px"
        >
          <Text fontFamily="body" fontSize="13px" color={colors.riskOff} flex="1">
            {deleteError}
          </Text>
          <Button
            variant="plain"
            onClick={() => setDeleteError(null)}
            color={colors.riskOff}
            cursor="pointer"
            fontSize="14px"
            px="2px"
            flexShrink={0}
            aria-label="Dismiss error"
          >
            <X size={12} />
          </Button>
        </Flex>
      )}
    </Flex>
  )
}

export { renderChat }
