// The chat pane's effects: stick-to-bottom, blob cleanup, the scope reset and the
// re-bind to a stream still in flight.

import { useCallback, useEffect, useRef } from 'react'
import { scopeKey } from '../../../services/devtoolsService'
import type { ChatScope } from '../../../services/devtoolsService'
import type { ChatState } from './chatState'
import type { Message, MicProps, StreamBuffer } from './types'

interface StickToBottomArgs {
  messagesContainerRef: ChatState['messagesContainerRef']
  setShouldAutoScroll: ChatState['setShouldAutoScroll']
  /** Only its LENGTH is read — the hook is pure geometry and knows nothing about chat.
   *  Widened from Message[] so the "How to run" transcript can reuse it with its own
   *  rows rather than grow a second copy of the trackpad-momentum handling. */
  displayMessages: readonly unknown[]
  loading: boolean
  streamingProgress: number
}

function useStickToBottom({
  messagesContainerRef, setShouldAutoScroll, displayMessages, loading, streamingProgress,
}: StickToBottomArgs) {
  // ── Stick-to-bottom, GEOMETRY ONLY: auto-scroll happens when the scroll
  // bottom is zero and never otherwise. Nothing here infers anything from the
  // content; it is a chat window, and all that matters is where the scroll is.
  // ───────────────────────────────────────────────────────────────────────────
  // 8px = "zero" with sub-pixel/momentum forgiveness. One number to tune if it
  // proves flaky on trackpads. No intent inference of any kind lives here.
  const PIN_THRESHOLD_PX = 8
  // Source of truth for FOLLOWING, as a ref: updated on every scroll frame
  // without a re-render. The mirrored state below only shows/hides the
  // jump-to-latest button (value-equal sets bail out, so it re-renders only on
  // the pinned⇄unpinned transition).
  const pinnedRef = useRef(true)

  const scrollToBottom = useCallback(() => {
    // INSTANT, never smooth: a smooth follow is an animation toward the bottom
    // that fights the user's upward wheel (the yank), and its final frames
    // land inside the threshold so the listener re-pins against their intent.
    // An instant scroll lands at the bottom before the listener runs, so the
    // recompute below is benign (it reads "at bottom" → pinned, which is true).
    const container = messagesContainerRef.current
    if (container) container.scrollTo({ top: container.scrollHeight, behavior: 'auto' })
  }, [])

  const handleMessagesScroll = useCallback(() => {
    const container = messagesContainerRef.current
    if (!container) return
    const distanceFromBottom = container.scrollHeight - container.scrollTop - container.clientHeight
    const pinned = distanceFromBottom <= PIN_THRESHOLD_PX
    pinnedRef.current = pinned
    setShouldAutoScroll(pinned)
  }, [])

  // The user's OWN action states intent to follow again: sending a message,
  // opening/switching a conversation, the jump-to-latest button.
  const rePin = useCallback(() => {
    pinnedRef.current = true
    setShouldAutoScroll(true)
  }, [])

  // THE one follow gate: every streaming append (trace rows, narration deltas,
  // the done frame) routes through here. Unpinned = the transcript holds
  // perfectly still no matter what streams in.
  const maybeFollowLiveEdge = useCallback(() => {
    if (pinnedRef.current) scrollToBottom()
  }, [scrollToBottom])

  useEffect(() => {
    maybeFollowLiveEdge()
  }, [displayMessages.length, loading, streamingProgress, maybeFollowLiveEdge])

  return { scrollToBottom, handleMessagesScroll, rePin }
}

interface ChatLifecycleArgs {
  displayMessages: Message[]
  liveBlobUrlsRef: ChatState['liveBlobUrlsRef']
  buffer: StreamBuffer | undefined
  readOnly: boolean
  loading: boolean
  messagesContainerRef: ChatState['messagesContainerRef']
  stopReadyRef: ChatState['stopReadyRef']
  setStopReady: ChatState['setStopReady']
  scope: ChatScope
  provisionalKeyRef: ChatState['provisionalKeyRef']
  setConversationId: ChatState['setConversationId']
  setMessages: ChatState['setMessages']
  setMessagesLoading: ChatState['setMessagesLoading']
  setLoadError: ChatState['setLoadError']
  setConvStats: ChatState['setConvStats']
}

function useChatLifecycle({
  displayMessages, liveBlobUrlsRef, buffer, readOnly, loading, messagesContainerRef,
  stopReadyRef, setStopReady, scope,
  provisionalKeyRef, setConversationId, setMessages, setMessagesLoading, setLoadError, setConvStats,
}: ChatLifecycleArgs) {
  // F12: revoke optimistic thumbnail object URLs once they leave `messages` (a
  // conversation reload/switch replaces the optimistic bubble with server data, whose
  // attachment urls are serve-routes). A blob: still present stays live — only ones no
  // longer referenced are revoked, so the visible source is never pulled early.
  useEffect(() => {
    const live = new Set<string>()
    for (const m of displayMessages) {
      for (const a of m.attachments ?? []) {
        if (a.url.startsWith('blob:')) live.add(a.url)
      }
    }
    for (const url of liveBlobUrlsRef.current) {
      if (!live.has(url)) URL.revokeObjectURL(url)
    }
    liveBlobUrlsRef.current = live
  }, [displayMessages])

  // On unmount, revoke ONLY the optimistic blob URLs that no live buffer still references —
  // a just-sent bubble that survives in a parent buffer (tab switch mid-stream) keeps its
  // thumbnail source alive so we don't double-revoke / blank the image on remount.
  const bufferRef = useRef(buffer)
  bufferRef.current = buffer
  useEffect(() => () => {
    const held = new Set<string>()
    for (const m of bufferRef.current?.messages ?? []) {
      for (const a of m.attachments ?? []) {
        if (a.url.startsWith('blob:')) held.add(a.url)
      }
    }
    liveBlobUrlsRef.current.forEach(url => { if (!held.has(url)) URL.revokeObjectURL(url) })
  }, [])

  // A read-only chat swaps the Composer for the read-only strip only once idle — a
  // response mid-stream keeps the live Composer so Stop isn't yanked away.
  const composerLocked = readOnly && !loading
  // If focus was in the composer textarea when the swap happens, move it to the messages
  // container so keyboard focus isn't dropped on a removed element.
  useEffect(() => {
    if (composerLocked && document.activeElement instanceof HTMLTextAreaElement) {
      messagesContainerRef.current?.focus()
    }
  }, [composerLocked])

  // Rehydrate the Stop affordance from the buffer: on remount mid-stream the local
  // stopReady is gone, so derive it from buffer.loading. Disarm when loading ends.
  useEffect(() => {
    if (loading) {
      if (!stopReadyRef.current) { stopReadyRef.current = true; setStopReady(true) }
    } else if (stopReadyRef.current) {
      stopReadyRef.current = false
      setStopReady(false)
    }
  }, [loading])

  // Switching projects or workspaces resets the open conversation so you never see another
  // one's chat. It resets only THIS view's selection + local server-loaded state — never the
  // parent-owned stream buffers, so a conversation left streaming keeps running.
  // Ref-guarded to REAL scope changes: a replayed effect on the same scope would wipe the
  // provisional key the re-bind below had just adopted.
  const resetForRef = useRef<string | undefined>(undefined)
  useEffect(() => {
    const at = scopeKey(scope)
    if (resetForRef.current === at) return
    resetForRef.current = at
    setConversationId(null)
    provisionalKeyRef.current = null
    setMessages([])
    setMessagesLoading(false)
    setLoadError(null)
    setConvStats({ tokens: 0, input: 0, output: 0, cost: 0 })
  }, [scope])

  return { composerLocked }
}

interface StreamBindingArgs {
  scope: ChatScope
  conversationId: string | null
  provisionalKeyRef: ChatState['provisionalKeyRef']
  findActiveBufferKey: MicProps['findActiveBufferKey']
  forceRender: ChatState['forceRender']
  setConversationId: ChatState['setConversationId']
  lastRekey: MicProps['lastRekey']
  refreshConversations: MicProps['refreshConversations']
}

function useStreamBinding({
  scope, conversationId, provisionalKeyRef, findActiveBufferKey, forceRender,
  setConversationId, lastRekey, refreshConversations,
}: StreamBindingArgs) {
  // Remount re-bind: once per mount / scope switch, adopt the live buffer if one is still
  // streaming (or is the sole finished-this-session answer), so leaving mid-stream and coming
  // back resumes the in-flight answer instead of a blank view. Fires ONCE per scope so an
  // explicit New Chat / select afterwards is never undone.
  const didRebindRef = useRef<string | undefined>(undefined)
  useEffect(() => {
    const at = scopeKey(scope)
    if (didRebindRef.current === at) return
    didRebindRef.current = at
    if (conversationId || provisionalKeyRef.current) return
    const liveKey = findActiveBufferKey()
    if (!liveKey) return
    if (liveKey.startsWith('new:')) { provisionalKeyRef.current = liveKey; forceRender(n => n + 1) }
    else { setConversationId(liveKey) }
  }, [scope, conversationId, findActiveBufferKey])

  // Provisional → real-id re-key (parent's done frame): a ChatTab that ADOPTED the
  // provisional key (a remount mid-stream) would otherwise keep
  // pointing at a Map entry that no longer exists — re-bind to the real conversation.
  useEffect(() => {
    if (!lastRekey) return
    if (provisionalKeyRef.current !== lastRekey.from) return
    provisionalKeyRef.current = null
    setConversationId(lastRekey.to)
    refreshConversations()
  }, [lastRekey, refreshConversations])
}

export { useStickToBottom, useChatLifecycle, useStreamBinding }
