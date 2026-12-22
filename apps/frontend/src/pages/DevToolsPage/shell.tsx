// The page's element tree. A plain function rather than a component ON PURPOSE — it
// returns the very same tree the single-file version built inline, so React reconciles
// it exactly as before (no new boundary between PageShellSimple and the room body, and
// no new remount seam the comments below are written around).
// The body is the pre-split code, unchanged; the destructured parameter names are the
// identifiers it already used.

import { FileDiff, X } from '@varic/ui/icons'
import { Box, Flex, Text, Button } from '@varic/ui'
import { PageShellSimple } from '../../design-system'
import { ErrorText } from '../../design-system/components/ErrorText'
import { CredentialCaveatToast } from './CredentialCaveatToast'
import { devtoolsService } from '../../services'
import TicketsTab from './TicketsTab'
import { WorkstreamChat } from './WorkstreamChat'
import { StreamInfoModal } from './Stream/StreamInfoModal'
import { ChatSplitHandle } from './ChatSplitHandle'
import { SPLIT_MIN } from './useChatSplitWidth'
import { RoomBar } from './Room/RoomBar'
import { ProviderHealthStrip } from './ProviderHealthStrip'
import { CircleCheck, RefreshCw, Rocket, TriangleAlert } from '@varic/ui/icons'
import { formatShipDate } from './pageHelpers'
import { shipsWhileBehind } from './Stream/streamStatus'
import { Rail } from './Rail'
import { renderCapabilityPanel } from './capabilityPanels'
import { TAB_LABELS } from './tabs'
import type { ShellArgs } from './shellTypes'

function shipButton(id: number, projectId: number, busy: boolean, act: ShellArgs['streamAction']) {
  return (
    <Button variant="ghost" disabled={busy} onClick={() => act(devtoolsService.shipStream(id, projectId))}
      px="13px" py="6px" h="auto" minH="auto" borderRadius="8px" fontSize="12px" fontWeight={700} bg="accent.solid" color="accent.fg" border="1px solid" borderColor="transparent"
      display="inline-flex" alignItems="center" gap="5px">
      <Rocket size={12} /> Ship this stream
    </Button>
  )
}

function renderShell({
  loadError, inRoom, inCapability, capabilityTab, leaveProject, goHome,
  selectCapability, shipToast, actionError, setActionError, contentRef, projectId,
  credentialCaveat, dismissCredentialCaveat,
  visibleStreams, streamsReady, openRoomConversation, setPendingFreshChat,
  fetchStreams, tickets, refreshBoard, isLocal,
  searchParams, runParam,
  isGeneral, selectedStream, selectedStreamObj, projectRepo,
  streamReadOnly, sview, setSview, selectGeneral, selectStream, dismissShipped,
  setInfoStream, infoStream, railHandover, conversations, activeConvKey,
  setPendingOpenConv, requestNewChat, handlePinConversation,
  toggleChanges, changesOpen, changesMaximized, streamBusy,
  streamAction, changesPaneEl, planPaneEl, chatTabEl, chatPanelId,
  railSplit, splitW, contentW, setSplitW, commitSplitW, resetSplitW,
  onboardingRail, onboardingPanel, boxDot, needsModel,
}: ShellArgs) {
  return (
    <PageShellSimple>
      {/* The old page-level project bar ("← Projects / name / mode badge") is gone —
          the global header's project switcher (NavProjectSwitcher) owns that now. */}
      {loadError && (
        <Box px="20px" py="10px" flexShrink={0}>
          <ErrorText>{loadError}</ErrorText>
        </Box>
      )}
      {/* Body: ONE icon rail (the workspace's or the project's — Rail.tsx) + content (a
          capability, or a room). */}
      <Flex direction="row" flex="1" minHeight="0" position="relative">
        <Rail projectId={projectId} active={inCapability ? capabilityTab : null} onSelect={selectCapability}
          onLeaveProject={leaveProject} onboardingRail={onboardingRail} boxDot={boxDot} />

        {onboardingPanel}

        {/* Ship-complete toast (F23) — clear feedback the moment a stream merges to main. */}
        {shipToast && (
          <Box position="fixed" bottom="20px" right="20px" zIndex={1000}
            bg="success.subtle" color="fg.default" border="1px solid" borderColor="success.solid"
            px="16px" py="11px" borderRadius="10px" fontSize="13px" fontWeight={700}>
            {shipToast}
          </Box>
        )}

        {/* Stream-action error toast — persists until dismissed (matches the rename toast). */}
        {actionError && (
          <Flex
            role="alert"
            position="fixed"
            bottom={shipToast ? '80px' : '24px'}
            right="24px"
            zIndex={9999}
            bg="danger.subtle"
            border="1px solid"
            borderColor="danger.solid"
            borderRadius="8px"
            px="14px"
            py="10px"
            align="center"
            gap="10px"
            boxShadow="md"
            maxW="340px"
          >
            <Text fontSize="13px" color="fg.default" flex="1">
              {actionError}
            </Text>
            <Button
              variant="plain"
              onClick={() => setActionError(null)}
              color="fg.muted"
              cursor="pointer"
              px="2px"
              flexShrink={0}
              aria-label="Dismiss error"
              _hover={{ color: 'fg.default' }}
            >
              <X size={12} />
            </Button>
          </Flex>
        )}

        <CredentialCaveatToast
          caveat={credentialCaveat}
          onDismiss={dismissCredentialCaveat}
          onOpen={(tab, section) => selectCapability(tab, section)}
        />

        {/* Content area */}
        <Box ref={contentRef} flex="1" overflow="clip" minWidth="0" display="flex" flexDirection="column">
          {/* A room is a project's: with none open there is no room to draw. Which room a
              workstream opens in is known only once the workstreams are read. */}
          {!inRoom || projectId === null ? renderCapabilityPanel({
            capabilityTab, projectId, chatTabEl, planPaneEl, visibleStreams, streamsReady, openRoomConversation,
            setPendingFreshChat, fetchStreams, setActionError, isLocal, needsModel, selectCapability,
            runParam, searchParams,
          }) : typeof selectedStream === 'number' && !streamsReady ? null : selectedStreamObj?.build ? (
            // Built by chatting: the chat is the whole room, with no tickets, board or room bar.
            <WorkstreamChat key={selectedStreamObj.id} projectId={projectId} stream={selectedStreamObj} streams={visibleStreams} onSelect={selectStream} onError={setActionError} onBack={goHome} onRefresh={fetchStreams} />
          ) : (
            <>
              {/* ONE contextual room bar — stream pill ▾ · [chat pill ▾ + New chat when the
                  plan pane owns the width] · Chat|Board · status slot · ⋯ menu. */}
              <RoomBar
                projectId={projectId}
                isGeneral={isGeneral}
                stream={selectedStreamObj}
                streams={visibleStreams}
                githubRepo={projectRepo}
                isLocal={isLocal}
                readOnly={streamReadOnly}
                sview={sview}
                onSview={setSview}
                onGoHome={goHome}
                onSelectGeneral={selectGeneral}
                onSelectStream={selectStream}
                onStreamsChanged={fetchStreams}
                onDismissShipped={dismissShipped}
                onShowInfo={setInfoStream}
                onDiscarded={() => void fetchStreams().then(goHome)}
                chatControlsVisible={railHandover}
                conversations={conversations}
                activeConvId={activeConvKey}
                onSelectConversation={(id) => setPendingOpenConv(id)}
                onNewChat={requestNewChat}
                onPinConversation={handlePinConversation}
                onActionError={setActionError}
                changesToggle={
                  /* R120: the in-app diff. Stream-scoped, so it needs a real stream (General owns
                     no branch) but neither a conversation nor a particular view. "What did the
                     agent change?" is as much a Board question as a Chat one. */
                  !isGeneral && selectedStreamObj ? (
                    <Button variant="ghost" onClick={toggleChanges} px="9px" py="4px" h="28px" minH="28px"
                      borderRadius="7px" fontSize="12px" fontWeight={700} display="inline-flex" alignItems="center" gap="5px"
                      border="1px solid" borderColor={changesOpen ? 'accent.solid' : 'border.default'}
                      bg={changesOpen ? 'accent.subtle' : 'bg.surface'} color={changesOpen ? 'accent.solid' : 'fg.muted'}
                      title="See what the agent changed on this workstream" aria-pressed={changesOpen}>
                      <FileDiff size={12} /> Changes
                    </Button>
                  ) : null
                }
                providerHealth={
                  <ProviderHealthStrip
                    projectId={projectId}
                    isLocal={isLocal}
                    onOpenIntegrations={() => selectCapability('integrations')}
                    onOpenProviders={() => selectCapability('settings', 'providers')}
                    onOpenModels={() => selectCapability('models')}
                    onOpenHarness={() => selectCapability('settings', 'providers')}
                  />
                }
                statusSlot={
                  /* Status slot — Sync with main (N) / Ship / Syncing / Conflict; logic
                     unchanged, relocated from the old header. The cut behind-main banner's
                     education now rides on the Sync button's tooltip. */
                  !isGeneral && selectedStreamObj ? (
                    <Flex align="center" gap="10px">
                    {selectedStreamObj.unreviewed_count ? (
                      // Counted done, and shippable: a review is advisory. Said beside whatever
                      // the workstream can do next, never instead of it.
                      <Text textStyle="bodySmall" fontSize="12px" color="warning.solid" display="inline-flex" alignItems="center" gap="4px" role="status"
                        title="Done and delivered, but the review could not run. The reason is on each ticket.">
                        <TriangleAlert size={13} /> {selectedStreamObj.unreviewed_count} not reviewed
                      </Text>
                    ) : null}
                    {/* Shipped renders null here — the shipped banner below owns that state. */
                    selectedStreamObj.merge_state === 'shipped' ? null
                    : selectedStreamObj.merge_state === 'delivering' ? (
                      <Text textStyle="bodySmall" fontSize="12px" color="fg.muted" role="status">Delivering…</Text>
                    ) : (selectedStreamObj.merge_state === 'syncing' || selectedStreamObj.merge_state === 'shipping') ? (
                      <Text textStyle="bodySmall" fontSize="12px" color="fg.muted">{selectedStreamObj.merge_state === 'syncing' ? 'Syncing…' : 'Shipping…'}</Text>
                    ) : selectedStreamObj.merge_state === 'conflict' ? (
                      <Text textStyle="bodySmall" fontSize="12px" color="danger.solid" display="inline-flex" alignItems="center" gap="4px">
                        <TriangleAlert size={13} /> Resolve below
                      </Text>
                    ) : selectedStreamObj.behind_count > 0 ? (
                      <>
                      <Button variant="ghost" disabled={streamBusy} onClick={() => streamAction(devtoolsService.syncStream(selectedStreamObj.id, projectId))}
                        title={`${selectedStreamObj.behind_count} new change${selectedStreamObj.behind_count > 1 ? 's' : ''} on main since this workstream started — sync before you can ship.`}
                        px="13px" py="6px" h="auto" minH="auto" borderRadius="8px" fontSize="12px" fontWeight={600} bg="bg.surface" color="fg.default" border="1px solid" borderColor="border.default"
                        display="inline-flex" alignItems="center" gap="5px">
                        <RefreshCw size={12} /> Sync with main ({selectedStreamObj.behind_count})
                      </Button>
                      {/* R133: a workstream that delivers by pull request is not made to Sync first. */}
                      {shipsWhileBehind(selectedStreamObj)
                        ? shipButton(selectedStreamObj.id, projectId, streamBusy, streamAction) : null}
                      </>
                    ) : selectedStreamObj.undelivered_count ? (
                      // Finished work that never reached its branch or pull request: Ship
                      // would present a PR that is not up to date, so it is not offered.
                      <Text textStyle="bodySmall" fontSize="12px" color="warning.solid" display="inline-flex" alignItems="center" gap="4px"
                        title="The work is done but was not delivered. Retry delivery from the ticket on the board.">
                        <TriangleAlert size={13} /> {selectedStreamObj.undelivered_count} not delivered
                      </Text>
                    ) : (selectedStreamObj.ticket_count > 0 && selectedStreamObj.done_count === selectedStreamObj.ticket_count) ? (
                      shipButton(selectedStreamObj.id, projectId, streamBusy, streamAction)
                    ) : null}
                    </Flex>
                  ) : null
                }
              />

              {/* Shipped banner — the stream merged to main and is now fully read-only. */}
              {!isGeneral && selectedStreamObj?.merge_state === 'shipped' && (
                <Box px="16px" py="8px" bg="success.subtle" borderBottom="1px solid" borderColor="border.default" flexShrink={0} role="status">
                  <Flex align="center" gap="8px">
                    <Box as="span" display="flex" color="success.solid" flexShrink={0}>
                      <CircleCheck size={15} aria-hidden="true" />
                    </Box>
                    <Text textStyle="bodySmall" fontSize="12.5px" color="fg.default" lineHeight="1.45">
                      <Text as="span" fontWeight={700}>
                        {(() => {
                          const shipDate = formatShipDate(selectedStreamObj.closed_at)
                          // The server's own sentence where a ship stopped short of the remote
                          // ("Shipped on this computer; PR #2 is still open; …").
                          const what = selectedStreamObj.ship_note || 'Shipped to main'
                          return shipDate ? `${what} · ${shipDate}` : what
                        })()}
                      </Text>
                      <Text as="span" color="fg.muted"> — this workstream is read-only. Start new work in {TAB_LABELS.chat} or a new workstream.</Text>
                    </Text>
                    <Box flex="1" />
                    <Button variant="ghost" onClick={selectGeneral}
                      fontSize="12px" fontWeight={700} color="success.solid" px="10px" py="4px" h="auto" minH="auto"
                      _hover={{ textDecoration: 'underline', bg: 'transparent' }}>
                      Go to {TAB_LABELS.chat}
                    </Button>
                  </Flex>
                </Box>
              )}

              {/* Behind-main banner: CUT (streams UX redesign) — the count + education
                  moved onto the Sync button (label + title tooltip) in the room bar. */}

              {/* Failed merge-op note (e.g. local ship refused on a dirty tree) — never a silent no-op */}
              {/* While delivering, the note is why the delivery is waiting (a copy of Varic too old to rename). */}
              {!isGeneral && selectedStreamObj && selectedStreamObj.merge_note && ['idle', 'delivering'].includes(selectedStreamObj.merge_state) && (
                <Box px="16px" py="7px" bg="warning.subtle" borderBottom="1px solid" borderColor="border.default" flexShrink={0}>
                  <Text textStyle="bodySmall" fontSize="12px" color="fg.default" display="inline-flex" alignItems="center" gap="6px">
                    <TriangleAlert size={13} />
                    {selectedStreamObj.merge_state === 'idle' && "Last stream operation didn't finish — "}
                    {selectedStreamObj.merge_note}
                  </Text>
                </Box>
              )}

              {/* Plain-language conflict card (real streams only) */}
              {!isGeneral && selectedStreamObj && selectedStreamObj.merge_state === 'conflict' && (
                <Box mx="16px" my="10px" px="15px" py="13px" borderRadius="10px" bg="danger.subtle" border="1px solid" borderColor="danger.solid" flexShrink={0}>
                  <Text textStyle="bodySmall" fontSize="12.5px" fontWeight={800} color="danger.solid" mb="4px" display="inline-flex" alignItems="center" gap="6px">
                    <TriangleAlert size={13} /> This stream overlaps with main
                  </Text>
                  <Text textStyle="bodySmall" fontSize="12.5px" color="fg.default" mb="10px">{selectedStreamObj.conflict_detail}</Text>
                  <Flex gap="8px" wrap="wrap">
                    {(selectedStreamObj.conflict_options.length ? selectedStreamObj.conflict_options : ['Keep this workstream', 'Keep main']).map((opt, i) => (
                      <Button key={i} variant="ghost" disabled={streamBusy}
                        onClick={() => streamAction(devtoolsService.resolveStreamConflict(selectedStreamObj.id, opt, projectId))}
                        px="12px" py="6px" h="auto" minH="auto" borderRadius="8px" fontSize="12px" fontWeight={600}
                        bg={i === 0 ? 'accent.solid' : 'bg.surface'} color={i === 0 ? 'accent.fg' : 'fg.default'}
                        border="1px solid" borderColor={i === 0 ? 'transparent' : 'border.default'}>
                        {opt}
                      </Button>
                    ))}
                  </Flex>
                </Box>
              )}

              {/* Body: Board or Chat (with an optional right pane on the split rail). */}
              <Box flex="1" minHeight="0" display="flex" flexDirection="column">
                {sview === 'board' ? (
                  // Changes rides alongside the Board too — it answers "what did the agent
                  // change?", which is as much a board question as a chat one. TicketsTab keeps
                  // slot 0 whether or not the pane is open, so toggling never remounts it.
                  <Flex flex="1" minHeight="0" minW="0">
                    <Box key="board" flex="1" minW="0" minHeight="0"
                      display={changesOpen && changesMaximized ? 'none' : 'flex'} flexDirection="column">
                      <TicketsTab projectId={projectId} tickets={tickets} onRefresh={refreshBoard}
                        streamId={typeof selectedStream === 'number' ? selectedStream : null}
                        delivering={selectedStreamObj?.merge_state === 'delivering'}
                        busy={selectedStreamObj?.merge_state === 'syncing' || selectedStreamObj?.merge_state === 'shipping'}
                        ownBranch={selectedStreamObj?.base_branch ?? ''}
                        userOwned={!!selectedStreamObj?.user_owned_branch}
                        onOpenChat={() => setSview('chat')} />
                    </Box>
                    {changesPaneEl}
                  </Flex>
                ) : (
                  // Stable tree shape: ChatTab keeps the SAME element position whether a right
                  // pane is open or closed, so no toggle ever remounts it (remount → null
                  // activeConvKey lift → split collapse → remount = the flicker loop).
                  // FIXED CHILD SLOTS, never spliced: chat, handle, changes, plan. The handle is
                  // a conditional EXPRESSION in its own slot — spliced into the array it would
                  // shift every later child's position and React would remount them. A new pane
                  // is APPENDED for the same reason: a slot at the end leaves every existing
                  // child's position untouched. Maximizing Changes only changes the chat slot's
                  // CSS — never the tree — so nothing remounts and the selected file and scroll
                  // positions survive (R121).
                  //
                  // This carried a fourth slot (the preview panel, between handle and changes)
                  // until the feature was removed; the invariant is the reason the removal was a
                  // deletion rather than a reshuffle.
                  <Flex direction="row" flex="1" minHeight="0" minW="0">
                    <Box key="chat" id={chatPanelId} minHeight="0"
                      display={changesOpen && changesMaximized ? 'none' : 'flex'} flexDirection="column"
                      {...(railSplit
                          // FB-21: the clamp in useChatSplitWidth is the single source of truth for
                          // the width — no maxW here. The seam moved onto ChatSplitHandle.
                          ? { flexBasis: `${splitW}px`, minW: `${SPLIT_MIN}px`, flexShrink: 0 }
                        : changesOpen
                          ? { flex: '1 1 0', minW: '560px' }
                        : { flex: '1' })}>
                      {chatTabEl}
                    </Box>
                    {railSplit && (
                      <ChatSplitHandle key="split" width={splitW} containerW={contentW}
                        containerRef={contentRef} onWidth={setSplitW} onCommit={commitSplitW}
                        onReset={resetSplitW} chatPanelId={chatPanelId} />
                    )}
                    {changesPaneEl}
                    {planPaneEl}
                  </Flex>
                )}
              </Box>
            </>
          )}
        </Box>
      </Flex>

      {/* F8: stream code-location info (branch / worktree / how to view + run) */}
      {infoStream && (
        <StreamInfoModal stream={infoStream} open={!!infoStream} onClose={() => setInfoStream(null)} />
      )}
    </PageShellSimple>
  )
}

export { renderShell }
