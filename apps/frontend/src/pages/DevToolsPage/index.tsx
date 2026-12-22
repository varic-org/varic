import { useEffect, useCallback, useId, useMemo, useRef, useState, type SetStateAction } from 'react'
import { conversationToReopen } from './reopenOnChat'
import { devtoolsService } from '../../services'
import { STREAMS_CHANGED, type TicketRow, type Stream } from '../../services/devtoolsService'
import type { StreamBuffer } from './ChatTab/types'
import { isLocalDesktopRunner } from '../../utils/runnerStatus'
import { pickActiveWorkspace } from '../../utils/activeWorkspace'
import { needsProject, projectsRedirectUrl } from '../../utils/deepLink'
import { useChatSplitWidth } from './useChatSplitWidth'
import { useDevToolsNav } from './navigation'
import { keepLastWorkstream, lastWorkstream } from './WorkstreamChat/StreamList'
import { useRouteCaveat } from './useRouteCaveat'
import { useRoomConversations } from './roomConversations'
import { useStreamOps } from './Stream/streamOps'
import { useBoardLive } from './useBoardLive'
import { useMicRecording } from './micRecording'
import { useChatActions } from './chatActions'
import { bufferAt } from './ChatTab/chatBuffers'
import { renderChangesPane, renderPlanPane, renderChatTab } from './panes'
import { renderShell } from './shell'
import { useOnboarding } from './Onboarding'
import { modelMissing } from './Onboarding/onboardingState'

// The DevTools shell: the hub every tab hangs off. It owns the state the tabs share —
// the open room, the lifted chat buffers — and hands the
// element tree to shell.tsx. Everything it used to hold inline now lives in a sibling
// (CODEBASE_RULEBOOK.md, "File size & structure").
//
// The hooks below are called in the ORDER THE SINGLE COMPONENT DECLARED THEM, which is
// why there are six of them rather than one: hook order is effect order, and a merged
// data layer would have moved effects past each other. Each `use*` call sits exactly
// where its first hook sat in the pre-split file.

export default function DevToolsPage() {
  const {
    navigate, searchParams, setSearchParams, projectId, streamParam, capabilityTab,
    inRoom, inCapability, selectedStream, sview, runParam, redirectPending,
    selectGeneral, selectStream, selectCapability, setSview, goHome, openRoomConversation, leaveProject,
  } = useDevToolsNav()

  // A create whose credential could not be sealed hands its caveat over on the
  // navigation; read + cleared here, FIRST, so its replace cannot undo ?conv's below.
  const { caveat: credentialCaveat, dismissCaveat: dismissCredentialCaveat } = useRouteCaveat()
  // ?conv is consumed once: copied into pendingOpenConv (ChatTab loads it, then
  // clears it via the consumed callback) and stripped from the URL.
  const convParam = searchParams.get('conv')
  // An open-target belongs to the room it was set in: one left unconsumed (ChatTab unmounted,
  // e.g. the rail left Chat before the latest-chat seed landed) must not open in the next
  // room. Clearing it in an effect on room change was too late: the new room's ChatTab
  // consumes it in its own effect, which runs before the parent's.
  const roomKey = `${projectId}|${streamParam}`
  const roomKeyRef = useRef(roomKey)
  roomKeyRef.current = roomKey
  const [pendingOpen, setPendingOpen] = useState<{ id: string; room: string } | null>(null)
  const pendingOpenConv = pendingOpen?.room === roomKey ? pendingOpen.id : null
  const setPendingOpenConv = useCallback((next: SetStateAction<string | null>) => {
    // The room is read when the target is set: React may run the updater in a later render,
    // by which time the page can be in another room.
    const room = roomKeyRef.current
    setPendingOpen(prev => {
      const id = typeof next === 'function' ? next(prev?.room === room ? prev.id : null) : next
      return id ? { id, room } : null
    })
  }, [])
  useEffect(() => {
    // Never mid-redirect: the strip below would undo it, and the retry reads as leaving a
    // room, which the stale-guard above answers by dropping this very claim (navigation.ts,
    // `redirectPending`). Waiting one commit costs nothing — the redirect carries `conv`.
    if (redirectPending || !convParam) return
    setPendingOpenConv(convParam)
    setSearchParams(p => { const n = new URLSearchParams(p); n.delete('conv'); return n }, { replace: true })
  }, [convParam, redirectPending, setSearchParams])

  const [pendingSeed, setPendingSeed] = useState<{ streamId: number; convId: string } | null>(null)
  // The active conversation key (real id, or a provisional 'new:*' key) lifted from ChatTab.
  const [activeConvKey, setActiveConvKey] = useState<string | null>(null)
  // Ref mirror for async guards (the FB-25 seed reads it at fetch-resolve time).
  const activeConvKeyRef = useRef<string | null>(null)
  useEffect(() => { activeConvKeyRef.current = activeConvKey }, [activeConvKey])
  // Changes (the in-app diff) is STREAM-scoped: a stream owns
  // one branch and one reused PR, and every chat in it lands on that branch. Keying this by
  // conversation would reload the same diff on every chat switch and claim they were different.
  const [changesOpenStreams, setChangesOpenStreams] = useState<Set<number>>(new Set())
  const [changesMaximized, setChangesMaximized] = useState(false)
  const streamKey = typeof selectedStream === 'number' ? selectedStream : null
  const changesOpen = streamKey !== null && changesOpenStreams.has(streamKey)
  // The open plan (chat-modes v1 §5). Conversation-scoped: a plan is
  // the product of one chat's turn, so it must not hang over another one.
  const [openPlan, setOpenPlan] = useState<{ planId: string; title: string; conversationId: string } | null>(null)
  // planId → the ticket ids Build produced. Lives here because BOTH the pane and
  // the transcript's card display it, and they must never disagree.
  const [plansBuilt, setPlansBuilt] = useState<Map<string, string[]>>(new Map())
  // The plan whose Build is in flight: claimed when the pane starts the extract,
  // and carried all the way to the batch-create call — approving the drafts IS the
  // Build, so that is where the server stamps the plan and the tickets get their
  // provenance. State, not a ref: the draft block below renders from it.
  // KEYED BY CONVERSATION, and carrying the REVISION the human approved.
  //
  // It was a single page-global id, which is wrong twice (both found by the review-sweep
  // over PR #451). (a) Two conversations can each have drafts in flight; the draft block
  // renders from this state, so a batch approved in chat B could be credited to the plan
  // claimed in chat A — a plan stamped built by tickets it never generated. (b) Without
  // the revision, the server's "the plan changed since these drafts were made" guard is
  // unreachable: it re-read the current revision one statement before comparing against
  // it, so it always matched and an edit landing between draft and approve was silently
  // snapshotted at the NEW bytes.
  const [buildingPlan, setBuildingPlan] =
    useState<ReadonlyMap<string, { id: string; revision?: number; content?: string }>>(new Map())
  // The same pair for reviews: reviewId → the ticket ids "Draft fix tickets" produced, and
  // the review whose draft is in flight. Same shape as plansBuilt/buildingPlanId on purpose
  // — a second mechanism for the same fact is how the two would disagree.
  //
  // HONEST LIMIT: session state, exactly like plansBuilt. A reload loses the link and the
  // review row offers its CTA again, because nothing persists which review a ticket came
  // from — that needs a `review_id` column on tickets, deliberately scoped out for now.
  const [reviewsBuilt, setReviewsBuilt] = useState<Map<string, string[]>>(new Map())
  // KEYED BY CONVERSATION, exactly like the plan claim above and for the same reason: two
  // chats can each have drafts in flight, and a page-global id credited whichever review
  // was claimed LAST — so approving a batch in chat B stamped "Tickets created" onto a
  // review in chat A, which had produced nothing. Reported on PR #451: the plan half of
  // this pair was made per-conversation and this half was left behind.
  const [buildingReview, setBuildingReview] =
    useState<ReadonlyMap<string, string>>(new Map())
  const toggleChanges = useCallback(() => {
    if (streamKey === null) return
    setChangesOpenStreams(prev => {
      const next = new Set(prev)
      if (next.has(streamKey)) next.delete(streamKey); else next.add(streamKey)
      return next
    })
    setChangesMaximized(false)
    setOpenPlan(null)
  }, [streamKey])
  // Opening a plan takes the right slot from whichever pane holds it.
  const openPlanPane = useCallback((p: { planId: string; title: string; conversationId: string }) => {
    setOpenPlan(p)
    setChangesMaximized(false)
    setChangesOpenStreams(prev => {
      if (streamKey === null || !prev.has(streamKey)) return prev
      const next = new Set(prev); next.delete(streamKey); return next
    })
  }, [streamKey])
  // A plan follows its own conversation out of view — switching chats closes it
  // rather than leaving another chat's plan open over this one.
  //
  // `activeConvKey === null` is New Chat / no conversation selected, and it used to be
  // treated as "keep it open": the guard demanded a DIFFERENT key rather than any key
  // other than the plan's own. So New Chat left the previous conversation's plan pane
  // open over an empty chat, and its Build wrote drafts into a conversation the user
  // was no longer looking at (found by the review-sweep over PR #451). No conversation
  // showing is precisely a conversation the plan does not belong to.
  useEffect(() => {
    setOpenPlan(prev => (prev && prev.conversationId !== activeConvKey ? null : prev))
  }, [activeConvKey])
  const closeChanges = useCallback(() => {
    if (streamKey === null) return
    setChangesOpenStreams(prev => {
      if (!prev.has(streamKey)) return prev
      const next = new Set(prev)
      next.delete(streamKey)
      return next
    })
    setChangesMaximized(false)
  }, [streamKey])
  // R121: Escape steps down exactly one level — out of full screen, never out of the pane or the
  // room. Inputs and open menus consume Escape first, so leave those alone.
  useEffect(() => {
    if (!changesMaximized) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      const el = document.activeElement as HTMLElement | null
      const tag = el?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || el?.isContentEditable || el?.closest('[role="menu"]')) return
      e.stopPropagation()
      setChangesMaximized(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [changesMaximized])
  // Switching streams or projects resets ChatTab in place (it does not remount). Drop the
  // stale active-conversation binding.
  useEffect(() => {
    setPendingSeed(null)
    setActiveConvKey(null)
    // FB-25 race: the state null above reaches activeConvKeyRef only via the ref-sync
    // effect a task later, but the room-entry seed fires its fetch in THIS commit — a
    // fast local backend can resolve first and read the previous room's stale binding.
    activeConvKeyRef.current = null
  }, [streamParam, projectId])

  // Board → Chat round-trip (F3): ChatTab unmounts on Board and loses its local
  // conversationId; without a live buffer to re-adopt, the remounted ChatTab would sit
  // unbound while the STALE activeConvKey up here kept the chat pill + preview pointing
  // at the old conversation (initial-null lift suppression never clears it). Fix by
  // RE-OPENING the conversation that was on screen: on the board→chat edge, feed the
  // real-id activeConvKey through the same consume-once open mechanism the Home cards
  // use. This cannot regress background-stream adoption — a live buffer still wins
  // (loadConversation's live-guard keeps buffer authority), provisional keys are
  // skipped (rebind owns those), and an explicit ?conv navigation wins via the guard.
  const prevSviewRef = useRef<'chat' | 'board'>(sview)
  useEffect(() => {
    const prev = prevSviewRef.current
    prevSviewRef.current = sview
    const reopen = conversationToReopen(prev, sview, convParam, activeConvKeyRef.current)
    if (reopen) setPendingOpenConv(reopen)
  }, [sview, convParam, activeConvKey])

  const [tickets, setTickets] = useState<TicketRow[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [projectName, setProjectName] = useState<string>('')
  // FB-3: repo slug (owner/repo) drives the "Open PR X→main" compare-URL; blank in local mode.
  const [projectRepo, setProjectRepo] = useState<string>('')
  const isLocal = isLocalDesktopRunner()

  // Streams (the primary navigation axis)
  const [streams, setStreams] = useState<Stream[]>([])
  // Only the newest read is kept: an older answer that lands late would undo it.
  const streamsRead = useRef(0)
  const fetchStreams = useCallback(() => {
    if (projectId === null) return Promise.resolve()
    const read = ++streamsRead.current
    return devtoolsService.getStreams(projectId).then(rows => { if (read === streamsRead.current) { setStreams(rows); setStreamsOf(projectId) } }).catch(() => undefined)
  }, [projectId])
  // The project whose workstreams have been read: until then nothing says which exist.
  const [streamsOf, setStreamsOf] = useState<number | null>(null)
  const streamsReady = streamsOf === projectId
  useEffect(() => { void fetchStreams() }, [fetchStreams])
  useEffect(() => {
    window.addEventListener(STREAMS_CHANGED, fetchStreams)
    return () => window.removeEventListener(STREAMS_CHANGED, fetchStreams)
  }, [fetchStreams])
  const selectedStreamObj = typeof selectedStream === 'number' ? streams.find(s => s.id === selectedStream) : undefined
  const isGeneral = selectedStream === 'general'
  // Shipped stream = fully read-only. General never locks.
  const streamReadOnly = !isGeneral && selectedStreamObj?.merge_state === 'shipped'

  // Where the chat pane is mounted: a room, or the Chat page (General). The conversation
  // list, its fetch and the room-entry seed all key off THIS, not `inRoom` — General left
  // the streams axis when it became a capability, and a list that only loaded in a room
  // would leave the Chat page's sidebar permanently empty.
  const chatMounted = inRoom || capabilityTab === 'chat'
  // Whose chats these are: the project's, else the workspace's (R556 — the workspace AI Chat
  // is about no project). The project's own workspace when open, else the active one.
  const [workspaceId, setWorkspaceId] = useState<number | null>(null)
  const chatScope = useMemo(
    () => projectId !== null ? projectId : workspaceId !== null ? { workspaceId } : null,
    [projectId, workspaceId],
  )

  const {
    roomStreamId, conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations,
    handlePinConversation, newChatToken, newChatTokenRef, requestNewChat,
    pendingFreshChat, setPendingFreshChat,
  } = useRoomConversations(chatScope, selectedStream, chatMounted)

  // Room entry: fetch the room's conversation list; leaving a room clears it. Lives
  // BELOW pendingFreshChat because the seed guard reads it at entry time.
  // FB-25: entering a room with no explicit target used to leave ChatTab unbound
  // ("Send a message to start a conversation") even when the stream had chats — the
  // rail's selectStream/selectGeneral never carried a ?conv. Seed the room's LATEST
  // conversation (Home's latestOf semantics: max latest_activity, pin-agnostic)
  // through the same consume-once mechanism the Home cards use (pendingOpenConv).
  // Never override another claim on the view: an explicit ?conv navigation, a promote
  // seed, or a Home fresh-chat request (all present at entry, checked here) — or,
  // checked at resolve time, an already-bound conversation / a live buffer (rebind
  // owns those; the seed itself lands in loadConversation, whose live-guard keeps
  // buffer authority if the seeded id IS the live one) / a "＋ New chat" claim made
  // while the fetch was in flight (ChatTab's reset nulls the other guards' state,
  // so the token ref is the only witness).
  useEffect(() => {
    if (!chatMounted) { setConversations([]); return }
    const seedable = !convParam && !pendingSeed && !pendingFreshChat
    const newChatClaim = newChatTokenRef.current
    let cancelled = false
    refreshConversations().then(list => {
      if (cancelled || !seedable || !list || list.length === 0) return
      if (newChatTokenRef.current !== newChatClaim) return
      if (activeConvKeyRef.current !== null) return
      if (findActiveBufferKey(roomStreamId) !== null) return
      const latest = list.reduce((a, b) => new Date(a.latest_activity).getTime() >= new Date(b.latest_activity).getTime() ? a : b)
      setPendingOpenConv(prev => prev ?? latest.id)
    })
    return () => { cancelled = true }
  }, [chatMounted, refreshConversations])  // entry-only by design: guards are read at entry / resolve, never re-run

  // Provisional buffer key → real conversation id re-key event (see startChatStream's
  // done frame). Lets a ChatTab that adopted the provisional key re-bind (omnibox flow).
  const [lastRekey, setLastRekey] = useState<{ from: string; to: string } | null>(null)

  const contentRef = useRef<HTMLDivElement | null>(null)
  // The CONTENT width, not window.innerWidth — sidebar + panel chrome mean the two differ,
  // and FB-21's clamp is only safe against the box the split actually lives in.
  const [contentW, setContentW] = useState(0)
  useEffect(() => {
    const el = contentRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(entries => {
      setContentW(entries[0]?.contentRect.width ?? 0)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // FB-21: draggable chat|pane split. Persisted globally, re-clamped on every resize tick.
  const { width: splitW, setWidth: setSplitW, commit: commitSplitW, reset: resetSplitW } = useChatSplitWidth(contentW)
  const chatPanelId = useId()

  const {
    shipToast, dismissShipped, visibleStreams, streamBusy, infoStream, setInfoStream,
    actionError, setActionError, streamAction,
  } = useStreamOps({
    streams, fetchStreams, selectedStream, selectGeneral,
  })

  // With a chat-built workstream the Workstreams tab opens one, the last one open here first:
  // the list beside its chat switches to the others.
  const built = visibleStreams.filter(s => s.build)
  const firstStream = (built.find(s => s.id === lastWorkstream(projectId)) ?? built[0])?.id
  const openBuilt = selectedStreamObj?.build ? selectedStreamObj.id : undefined
  useEffect(() => { if (projectId !== null && openBuilt !== undefined) keepLastWorkstream(projectId, openBuilt) }, [projectId, openBuilt])
  useEffect(() => {
    if (capabilityTab === 'streams' && !inRoom && !redirectPending && projectId !== null && firstStream !== undefined) selectStream(firstStream)
  }, [capabilityTab, inRoom, redirectPending, projectId, firstStream])

  // No project open is the WORKSPACE shell — unless the address asks for something only a
  // project has, which goes to the project list to be picked, carrying the ask.
  // A boolean dependency, not `searchParams`: this effect also loads the project, and taking
  // a dependency on the search string would refetch it on every tab and section change.
  const pickFirst = projectId === null && needsProject(searchParams.toString())
  useEffect(() => {
    if (projectId === null) {
      // Leaving a project for the workspace keeps this page mounted: drop what was its.
      setProjectName(''); setProjectRepo(''); setStreams([]); setTickets([])
      // The live URL: at the instant the bounce fires, window.location IS the URL asked for.
      if (pickFirst) navigate(projectsRedirectUrl(window.location.search))
      devtoolsService.listWorkspaces()
        .then(ws => setWorkspaceId(pickActiveWorkspace(ws)?.id ?? null))
        .catch(() => setWorkspaceId(null))
      return
    }
    devtoolsService.getProject(projectId)
      .then(project => { setProjectName(project.name); setProjectRepo(project.github_repo ?? ''); setWorkspaceId(project.workspace_id ?? null) })
      .catch(console.error)
  }, [projectId, pickFirst, navigate])

  const fetchAll = useCallback(() => {
    if (projectId === null) return
    setLoadError(null)
    Promise.all([
      devtoolsService.getTickets(projectId).then(setTickets),
    ]).catch(() => setLoadError('Could not load this project’s data — check your connection and try again.'))
  }, [projectId])

  useEffect(() => { fetchAll() }, [fetchAll])
  useEffect(() => { if (sview === 'board') { fetchAll(); fetchStreams() } }, [sview, fetchAll, fetchStreams])
  // What a finished job changes besides its own card: the workstream header (Ship) and the
  // Changes pane. `changesEpoch` is the pane's cue to read again without starting over.
  const [changesEpoch, setChangesEpoch] = useState(0)
  const refreshDerived = useCallback(() => { fetchStreams(); setChangesEpoch(n => n + 1) }, [fetchStreams])
  const refreshBoard = useCallback(() => { fetchAll(); refreshDerived() }, [fetchAll, refreshDerived])
  useBoardLive({
    projectId, enabled: inRoom, delivering: streams.some(s => s.merge_state === 'delivering'),
    tickets, setTickets, onSettled: refreshDerived,
  })

  const {
    isRecording, micError, setMicError, isTranscribing, committedTextRef,
    chatSetInputRef, handleToggleRecording,
  } = useMicRecording(`${selectedStream}/${sview}/${capabilityTab}`)

  // ─── Chat/extract stream buffers lifted here so streaming survives tab switches ──
  // A ref-held Map (never triggers a render on mutation) + a version counter that we
  // bump after mutating a buffer — deltas fire many times/turn, so we mutate the buffer
  // object in place then force a re-render. The fetch loop lives in this parent closure,
  // so it keeps running (writing into chatBuffersRef.current) even after ChatTab unmounts
  // on a tab/stream/view switch. Provisional keys ('new:*') cover a brand-new conversation
  // whose real id only arrives in the done frame — we re-key the SAME buffer object then.
  const chatBuffersRef = useRef<Map<string, StreamBuffer>>(new Map())
  const [, setChatBufferVersion] = useState(0)
  const bumpBuffers = useCallback(() => setChatBufferVersion(v => v + 1), [])
  const getBuffer = useCallback((convKey: string) => bufferAt(chatBuffersRef.current, convKey), [])

  const {
    findActiveBufferKey, bumpBuffer, dismissBuffer,
    startChatStream, startExtract, stopChatStream,
  } = useChatActions({
    projectId, chatScope, chatBuffersRef, bumpBuffers,
    isLocal, setLastRekey, setBuildingPlan, setBuildingReview,
  })

  // The chat column runs on the resizable rail whenever the plan pane holds the split.
  // ONE width and one handle serve it; a second split mechanism would be a second stored
  // width fighting the first over the same localStorage key.
  const onboarding = useOnboarding({ projectId, projectName, tab: inCapability ? capabilityTab : null, onGo: selectCapability })

  const railSplit = openPlan !== null
  const planningChat = sview === 'chat' && openPlan !== null
  // R22's grammar, and it is the RAIL that triggers it: once the chat column is on the
  // ~420px rail, a 268px conversation list inside it leaves ~150px of transcript — one
  // character per line, a clipped placeholder. So the list hands over to the room bar's
  // chat pill ▾. Shipping the plan pane on the rail without this handover is what crushed
  // the chat column.
  // ROOM-scoped: the handover's replacement list is the ROOM BAR's chat pill ▾, and the
  // Chat page has no room bar. There the plan pane shares the width with the chat column
  // instead of taking the rail, so the sidebar can stay.
  const railHandover = inRoom && planningChat

  const changesPaneEl = renderChangesPane({
    changesMaximized, sview, changesOpen, selectedStreamObj, projectId,
    isLocal, setChangesMaximized, closeChanges, changesEpoch,
  })
  const planPaneEl = renderPlanPane({
    openPlan, projectId, projectName, plansBuilt, chatBuffersRef, startExtract,
    selectedStream, setOpenPlan,
  })
  const chatTabEl = renderChatTab({
    openPlanPane, plansBuilt, reviewsBuilt, activeConvKey, buildingPlan, setPlansBuilt,
    setBuildingPlan, buildingReview, setReviewsBuilt, setBuildingReview,
    projectId, chatScope, workspaceId, selectedStream, streamReadOnly,
    conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations, handlePinConversation,
    railHandover, pendingOpenConv, setPendingOpenConv, pendingFreshChat,
    setPendingFreshChat, newChatToken, requestNewChat, lastRekey, isLocal, isRecording, micError,
    setMicError, isTranscribing, committedTextRef, handleToggleRecording, chatSetInputRef,
    selectStream, pendingSeed, setActiveConvKey, getBuffer,
    findActiveBufferKey, bumpBuffer, dismissBuffer, startChatStream, startExtract,
    stopChatStream,
    onOpenIntegrations: () => selectCapability('integrations'),
    boxOffline: onboarding.boxOffline,
  })

  return renderShell({
    loadError, inRoom, inCapability, capabilityTab, leaveProject, goHome,
    selectCapability, shipToast, actionError, setActionError, contentRef, projectId,
    visibleStreams, streamsReady, credentialCaveat, dismissCredentialCaveat, openRoomConversation, setPendingFreshChat,
    fetchStreams, tickets, refreshBoard, isLocal,
    searchParams, runParam, setSearchParams, isGeneral, selectedStream,
    selectedStreamObj, projectRepo, streamReadOnly, sview, setSview, selectGeneral,
    selectStream, dismissShipped, setInfoStream, infoStream, railHandover, conversations,
    activeConvKey, setPendingOpenConv, requestNewChat, handlePinConversation,
    toggleChanges, changesOpen, changesMaximized, streamBusy,
    streamAction, changesPaneEl, planPaneEl, chatTabEl, chatPanelId,
    railSplit, splitW, contentW, setSplitW, commitSplitW, resetSplitW,
    onboardingRail: onboarding.railItem, onboardingPanel: onboarding.panel,
    boxDot: onboarding.boxDot,
    needsModel: modelMissing(onboarding.readiness),
  })
}
