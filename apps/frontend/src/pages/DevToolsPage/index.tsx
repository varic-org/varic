import { useEffect, useCallback, useMemo, useRef, useState, type SetStateAction } from 'react'
import { devtoolsService } from '../../services'
import type { Stream } from '../../services/devtoolsService'
import type { StreamBuffer } from './ChatTab/types'
import { isLocalDesktopRunner } from '../../utils/runnerStatus'
import { pickActiveWorkspace } from '../../utils/activeWorkspace'
import { needsProject, projectsRedirectUrl } from '../../utils/deepLink'
import { useDevToolsNav } from './navigation'
import { keepLastWorkstream, lastWorkstream } from './WorkstreamChat/StreamList'
import { useRouteCaveat } from './useRouteCaveat'
import { useRoomConversations } from './roomConversations'
import { useMicRecording } from './micRecording'
import { useChatActions } from './chatActions'
import { bufferAt } from './ChatTab/chatBuffers'
import { renderChatTab } from './panes'
import { renderShell } from './shell'
import { useOnboarding } from './Onboarding'
import { modelMissing } from './Onboarding/onboardingState'

// The DevTools shell: the hub every tab hangs off. It owns the state the tabs share —
// the open workstream, the lifted chat buffers — and hands the element tree to shell.tsx.

export default function DevToolsPage() {
  const {
    navigate, searchParams, setSearchParams, projectId, streamParam, capabilityTab,
    inRoom, inCapability, selectedStream, runParam,
    selectStream, selectCapability, goHome, leaveProject,
  } = useDevToolsNav()

  // A create whose credential could not be sealed hands its caveat over on the
  // navigation; read + cleared here, FIRST, so its replace cannot undo ?conv's below.
  const { caveat: credentialCaveat, dismissCaveat: dismissCredentialCaveat } = useRouteCaveat()
  // ?conv is consumed once: copied into pendingOpenConv (ChatTab loads it, then
  // clears it via the consumed callback) and stripped from the URL.
  const convParam = searchParams.get('conv')
  // An open-target belongs to the page it was set on: one left unconsumed (ChatTab unmounted
  // before the latest-chat seed landed) must not open somewhere else.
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
    if (!convParam) return
    setPendingOpenConv(convParam)
    setSearchParams(p => { const n = new URLSearchParams(p); n.delete('conv'); return n }, { replace: true })
  }, [convParam, setSearchParams])

  // The active conversation key (real id, or a provisional 'new:*' key) lifted from ChatTab.
  const [activeConvKey, setActiveConvKey] = useState<string | null>(null)
  // Ref mirror for async guards (the entry seed reads it at fetch-resolve time).
  const activeConvKeyRef = useRef<string | null>(null)
  useEffect(() => { activeConvKeyRef.current = activeConvKey }, [activeConvKey])
  // Switching projects resets ChatTab in place (it does not remount). Drop the stale
  // active-conversation binding, in the ref too: the entry seed fires in this commit.
  useEffect(() => {
    setActiveConvKey(null)
    activeConvKeyRef.current = null
  }, [streamParam, projectId])

  const [projectName, setProjectName] = useState<string>('')
  const isLocal = isLocalDesktopRunner()
  const [actionError, setActionError] = useState<string | null>(null)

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
  const selectedStreamObj = selectedStream !== null ? streams.find(s => s.id === selectedStream) : undefined

  // AI Chat is a capability: its list, its fetch and the entry seed live only there.
  const chatMounted = !inRoom && capabilityTab === 'chat'
  // Whose chats these are: the project's, else the workspace's. The project's own workspace
  // when open, else the active one.
  const [workspaceId, setWorkspaceId] = useState<number | null>(null)
  const chatScope = useMemo(
    () => projectId !== null ? projectId : workspaceId !== null ? { workspaceId } : null,
    [projectId, workspaceId],
  )

  const {
    conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations,
    handlePinConversation, newChatToken, newChatTokenRef, requestNewChat,
  } = useRoomConversations(chatScope, chatMounted)

  // Entering AI Chat with no explicit target opens its latest conversation, through the
  // same consume-once mechanism ?conv uses. It never overrides another claim on the view:
  // an explicit ?conv (checked at entry), or — checked when the list lands — an
  // already-bound conversation, a live buffer, or a New chat asked for meanwhile.
  useEffect(() => {
    if (!chatMounted) { setConversations([]); return }
    const seedable = !convParam
    const newChatClaim = newChatTokenRef.current
    let cancelled = false
    refreshConversations().then(list => {
      if (cancelled || !seedable || !list || list.length === 0) return
      if (newChatTokenRef.current !== newChatClaim) return
      if (activeConvKeyRef.current !== null) return
      if (findActiveBufferKey() !== null) return
      const latest = list.reduce((a, b) => new Date(a.latest_activity).getTime() >= new Date(b.latest_activity).getTime() ? a : b)
      setPendingOpenConv(prev => prev ?? latest.id)
    })
    return () => { cancelled = true }
  }, [chatMounted, refreshConversations])  // entry-only by design: guards are read at entry / resolve, never re-run

  // Provisional buffer key → real conversation id re-key event (see startChatStream's
  // done frame). Lets a ChatTab that adopted the provisional key re-bind.
  const [lastRekey, setLastRekey] = useState<{ from: string; to: string } | null>(null)

  // The Workstreams tab opens a workstream, the last one open here first: the list beside
  // its chat switches to the others. An address naming none that exists goes back to the tab.
  const firstStream = (streams.find(s => s.id === lastWorkstream(projectId)) ?? streams[0])?.id
  const openStream = selectedStreamObj?.id
  useEffect(() => { if (projectId !== null && openStream !== undefined) keepLastWorkstream(projectId, openStream) }, [projectId, openStream])
  useEffect(() => {
    if (capabilityTab === 'streams' && !inRoom && projectId !== null && streamsReady && firstStream !== undefined) selectStream(firstStream)
  }, [capabilityTab, inRoom, projectId, streamsReady, firstStream])
  useEffect(() => {
    if (inRoom && (projectId === null || (streamsReady && openStream === undefined))) goHome()
  }, [inRoom, projectId, streamsReady, openStream])

  // No project open is the WORKSPACE shell — unless the address asks for something only a
  // project has, which goes to the project list to be picked, carrying the ask.
  // A boolean dependency, not `searchParams`: this effect also loads the project, and taking
  // a dependency on the search string would refetch it on every tab and section change.
  const pickFirst = projectId === null && needsProject(searchParams.toString())
  useEffect(() => {
    if (projectId === null) {
      // Leaving a project for the workspace keeps this page mounted: drop what was its.
      setProjectName(''); setStreams([])
      // The live URL: at the instant the bounce fires, window.location IS the URL asked for.
      if (pickFirst) navigate(projectsRedirectUrl(window.location.search))
      devtoolsService.listWorkspaces()
        .then(ws => setWorkspaceId(pickActiveWorkspace(ws)?.id ?? null))
        .catch(() => setWorkspaceId(null))
      return
    }
    devtoolsService.getProject(projectId)
      .then(project => { setProjectName(project.name); setWorkspaceId(project.workspace_id ?? null) })
      .catch(console.error)
  }, [projectId, pickFirst, navigate])

  const {
    isRecording, micError, setMicError, isTranscribing, committedTextRef,
    chatSetInputRef, handleToggleRecording,
  } = useMicRecording(`${selectedStream}/${capabilityTab}`)

  // Chat stream buffers live here so streaming survives tab switches: a ref-held Map
  // (mutated in place, many times a turn) plus a version counter bumped to re-render.
  // Provisional keys ('new:*') cover a new conversation whose real id only arrives in the
  // done frame — the SAME buffer object is re-keyed then.
  const chatBuffersRef = useRef<Map<string, StreamBuffer>>(new Map())
  const [, setChatBufferVersion] = useState(0)
  const bumpBuffers = useCallback(() => setChatBufferVersion(v => v + 1), [])
  const getBuffer = useCallback((convKey: string) => bufferAt(chatBuffersRef.current, convKey), [])

  const {
    findActiveBufferKey, dismissBuffer, startChatStream, stopChatStream,
  } = useChatActions({ chatScope, chatBuffersRef, bumpBuffers, isLocal, setLastRekey })

  const onboarding = useOnboarding({ projectId, projectName, tab: inCapability ? capabilityTab : null, onGo: selectCapability })

  const chatTabEl = renderChatTab({
    projectId, chatScope, workspaceId,
    conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations, handlePinConversation,
    pendingOpenConv, setPendingOpenConv, newChatToken, requestNewChat, lastRekey, isLocal, isRecording, micError,
    setMicError, isTranscribing, committedTextRef, handleToggleRecording, chatSetInputRef,
    setActiveConvKey, getBuffer, findActiveBufferKey, dismissBuffer, startChatStream,
    stopChatStream,
    onOpenIntegrations: () => selectCapability('integrations'),
    boxOffline: onboarding.boxOffline,
  })

  return renderShell({
    inRoom, inCapability, capabilityTab, leaveProject, goHome,
    selectCapability, actionError, setActionError, projectId,
    credentialCaveat, dismissCredentialCaveat, streams, streamsReady,
    fetchStreams, isLocal, searchParams, runParam,
    selectedStreamObj, selectStream, chatTabEl,
    onboardingRail: onboarding.railItem, onboardingPanel: onboarding.panel,
    boxDot: onboarding.boxDot,
    needsModel: modelMissing(onboarding.readiness),
  })
}
