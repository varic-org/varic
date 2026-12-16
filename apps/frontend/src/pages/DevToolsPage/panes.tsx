// The three right-hand / centre elements the shell composes: the Changes pane, the
// plan pane and the chat element. Plain functions returning the very element trees the
// single-file version built inline — NOT components — so React reconciles them exactly
// as before and no new boundary appears between the shell and ChatTab.
//
// Bodies are the pre-split code from DevToolsPage, unchanged; only the `const … =` that
// opened each one is now a `return`.

import { Box } from '@varic/ui'
import { ChangesPanel } from './ChangesPanel'
import { PlanPane } from './PlanPane'
import ChatTab from './ChatTab'
import type { ChangesPaneArgs, ChatTabArgs, PlanPaneArgs } from './shellTypes'

function renderChangesPane({
  changesMaximized, changesOpen, selectedStreamObj, projectId,
  isLocal, setChangesMaximized, closeChanges, changesEpoch,
}: ChangesPaneArgs) {
  // The Changes pane, shared verbatim by the Chat and Board bodies. It is the LAST child in
  // whichever body renders it, so opening or closing it never shifts a sibling's position —
  // which is what keeps the board from remounting.
  const changesPaneLayout = changesMaximized
    ? { flex: '1', minW: '0' }
    : { flex: '0 0 420px', w: '420px', minW: '380px', maxW: '420px' }
  return changesOpen && selectedStreamObj && projectId !== null ? (
    <Box key="changes" {...changesPaneLayout} minHeight="0" display="flex"
      bg="bg.canvas" p={changesMaximized ? '8px 12px' : '10px 12px'}>
      <ChangesPanel
        /* Keyed by stream so switching streams starts a clean pane, and NOT by conversation —
           every chat in a stream shares its branch. */
        key={selectedStreamObj.id}
        projectId={projectId}
        stream={selectedStreamObj}
        isLocal={isLocal}
        maximized={changesMaximized}
        refreshKey={changesEpoch}
        onToggleMaximize={() => setChangesMaximized(v => !v)}
        onClose={closeChanges}
      />
    </Box>
  ) : null
}

function renderPlanPane({
  openPlan, projectId, projectName, plansBuilt, chatBuffersRef, startExtract,
  selectedStream, setOpenPlan,
}: PlanPaneArgs) {
  // The plan pane — the LAST fixed slot in the chat body, for the same reason the
  // Changes pane is appended: a new slot at the end leaves every existing child's
  // position untouched, so nothing above it remounts when it opens or closes. It
  // shares the split rail with the plan pane (one right pane at a time), which is
  // why it needs no width machinery of its own — but sharing the rail means sharing
  // R22's handover too (railHandover), or the list eats the rail the chat is on.
  return openPlan && projectId !== null ? (
    <Box key="plan" flex="1 1 0" minW="0" minHeight="0" display="flex"
      bg="bg.canvas" p="10px 12px">
      <PlanPane
        /* Keyed by plan so opening a second plan starts a clean fetch. */
        key={openPlan.planId}
        projectId={projectId}
        projectName={projectName}
        planId={openPlan.planId}
        title={openPlan.title}
        ticketIds={plansBuilt.get(openPlan.planId)}
        building={!!chatBuffersRef.current.get(openPlan.conversationId)?.extracting}
        onBuild={(planRevision, planContent) => startExtract(
          openPlan.conversationId, openPlan.conversationId,
          typeof selectedStream === 'number' ? selectedStream : null,
          { planId: openPlan.planId, planRevision, planContent })}
        onClose={() => setOpenPlan(null)}
      />
    </Box>
  ) : null
}

function renderChatTab({
  openPlanPane, plansBuilt, reviewsBuilt, activeConvKey, buildingPlan, setPlansBuilt,
  setBuildingPlan, buildingReview, setReviewsBuilt, setBuildingReview,
  projectId, chatScope, workspaceId, selectedStream, streamReadOnly,
  conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations, handlePinConversation,
  railHandover, pendingOpenConv, setPendingOpenConv, pendingFreshChat,
  setPendingFreshChat, newChatToken, requestNewChat, lastRekey, isLocal, isRecording, micError,
  setMicError, isTranscribing, committedTextRef, handleToggleRecording, chatSetInputRef,
  selectStream, pendingSeed, setActiveConvKey, getBuffer,
  findActiveBufferKey, bumpBuffer, dismissBuffer, startChatStream, startExtract,
  stopChatStream, onOpenIntegrations, boxOffline,
}: ChatTabArgs) {
  // Chat element — shared by the Chat PAGE (General: `selectedStream` is null, so `streamId`
  // below is null) and a stream's Chat view. One element for both, so the two surfaces can
  // never drift apart. No chat until it is known whose chats these are.
  if (chatScope === null) return null
  return (
    <ChatTab
      onOpenPlan={openPlanPane}
      plansBuilt={plansBuilt}
      reviewsBuilt={reviewsBuilt}
      buildingPlan={activeConvKey === null ? null : (buildingPlan.get(activeConvKey) ?? null)}
      onTicketsCreated={(ids) => {
        // At most one claim is live (startExtract sets both from one `source`), so these
        // are independent ifs rather than a branch — whichever card asked gets its answer.
        const claim = activeConvKey === null ? null : buildingPlan.get(activeConvKey)
        if (claim) {
          setPlansBuilt(prev => new Map(prev).set(claim.id, ids))
          setBuildingPlan(prev => {
            const next = new Map(prev); next.delete(activeConvKey!); return next
          })
        }
        const reviewClaim = activeConvKey === null ? null : buildingReview.get(activeConvKey)
        if (reviewClaim) {
          setReviewsBuilt(prev => new Map(prev).set(reviewClaim, ids))
          setBuildingReview(prev => {
            const next = new Map(prev); next.delete(activeConvKey!); return next
          })
        }
      }}
      projectId={projectId}
      scope={chatScope}
      workspaceId={workspaceId}
      streamId={typeof selectedStream === 'number' ? selectedStream : null}
      readOnly={streamReadOnly}
      conversations={conversations}
      conversationsFor={conversationsFor}
      conversationsLoading={conversationsLoading}
      onConversationsChange={setConversations}
      refreshConversations={refreshConversations}
      onPinConversation={handlePinConversation}
      panelHidden={railHandover}
      openConversationId={pendingOpenConv}
      onOpenConversationConsumed={() => setPendingOpenConv(null)}
      openFreshChat={pendingFreshChat}
      onOpenFreshChatConsumed={() => setPendingFreshChat(false)}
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
      onOpenStream={selectStream}
      seedConversationId={pendingSeed?.streamId === (typeof selectedStream === 'number' ? selectedStream : null) ? pendingSeed.convId : null}
      onActiveConversationChange={setActiveConvKey}
      getBuffer={getBuffer}
      findActiveBufferKey={findActiveBufferKey}
      bumpBuffer={bumpBuffer}
      dismissBuffer={dismissBuffer}
      startChatStream={startChatStream}
      startExtract={startExtract}
      stopChatStream={stopChatStream}
      onOpenIntegrations={onOpenIntegrations}
      boxOffline={boxOffline}
    />
  )
}

export { renderChangesPane, renderPlanPane, renderChatTab }
