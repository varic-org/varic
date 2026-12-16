// The room's conversation list, lifted out of ChatTab so the room bar's chat pill ▾
// and the adaptive panel render the SAME list. Also the two "＋ New chat" claims (the
// room-bar token and the Home-card consume-once flag), because they are read by the
// room-entry seed that sits right below this block in the shell.
//
// Bodies are the pre-split code from DevToolsPage, unchanged. The hook is called at the
// exact point the component declared `roomStreamId`, so hook order is untouched.

import { useCallback, useRef, useState } from 'react'
import { devtoolsService } from '../../services'
import type { ChatScope, ConversationSummary } from '../../services/devtoolsService'
import { isWorkspaceScope, scopeKey } from '../../services/devtoolsService'
import { syncedList, useCloudSync } from './ChatTab/useCloudSync'

function useRoomConversations(
  /** The project's chats, or the workspace's with no project; null until known. */
  scope: ChatScope | null,
  selectedStream: 'general' | number | null,
  /** The chat pane is mounted — in a room, or on the Chat page (General). */
  chatMounted: boolean,
) {
  // ── Room conversation list, lifted here (streams UX redesign) ──────────────
  // The adaptive panel (in ChatTab) and the room bar's chat pill ▾ render the SAME
  // list, and the pill lives outside ChatTab — so the parent owns it.
  const roomStreamId = typeof selectedStream === 'number' ? selectedStream : null
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  // Whose chats `conversations` holds: it stays the last scope's until this one's list lands.
  const [conversationsFor, setConversationsFor] = useState<ChatScope | null>(null)
  // Which list's fetch has SETTLED (landed or failed): until this one's has, the chat shows
  // skeletons, never "No conversations yet". A failure settles too, so it is never eternal.
  const listKey = scope === null ? null : `${scopeKey(scope)}:${roomStreamId ?? ''}`
  const [settledKey, setSettledKey] = useState<string | null>(null)
  const conversationsLoading = chatMounted && listKey !== null && settledKey !== listKey
  const sortConversations = (list: ConversationSummary[]): ConversationSummary[] =>
    [...list].sort((a, b) => {
      if (a.pinned === b.pinned) return new Date(b.latest_activity).getTime() - new Date(a.latest_activity).getTime()
      return a.pinned ? -1 : 1
    })
  // Returns the sorted list (null on skip/error) so the room-entry effect below can
  // seed the latest conversation from the SAME fetch — the state alone can't be used
  // for that (it still holds the previous room's list until this resolves).
  const refreshConversations = useCallback(() => {
    if (scope === null || !chatMounted) return Promise.resolve<ConversationSummary[] | null>(null)
    // The desktop's landing chat: what waited goes out first, and the hosted chats with no copy
    // here are listed beside this computer's (mergeRows, ChatTab/cloudSync.ts).
    const list = () => devtoolsService.listConversations(scope, roomStreamId)
    return (isWorkspaceScope(scope) ? syncedList(scope.workspaceId, list) : list())
      .then(list => {
        const sorted = sortConversations(list)
        setConversations(sorted)
        setConversationsFor(scope)
        return sorted
      })
      .catch((): ConversationSummary[] | null => null)
      .finally(() => setSettledKey(`${scopeKey(scope)}:${roomStreamId ?? ''}`))
  }, [scope, roomStreamId, chatMounted])
  useCloudSync(scope !== null && isWorkspaceScope(scope) && chatMounted, refreshConversations)

  const handlePinConversation = useCallback((id: string) => {
    if (scope === null) return
    // Optimistic toggle + re-sort; reconcile with the server, roll back on failure.
    setConversations(prev => sortConversations(prev.map(c => c.id === id ? { ...c, pinned: !c.pinned } : c)))
    devtoolsService.togglePinConversation(id, scope)
      .then(serverConv => {
        setConversations(prev => sortConversations(prev.map(c => c.id === id ? { ...c, pinned: serverConv.pinned } : c)))
      })
      .catch(() => {
        setConversations(prev => sortConversations(prev.map(c => c.id === id ? { ...c, pinned: !c.pinned } : c)))
      })
  }, [scope])

  // "＋ New chat" from the room bar — a token ChatTab consumes (it owns the reset).
  // The ref shadows the token synchronously so the room-entry seed (below) can see
  // a claim made WHILE its fetch was in flight — ChatTab's reset nulls the very
  // state (activeConvKey, live buffer) the resolve-time guards read, so without
  // this the seed would stomp the fresh chat the user explicitly requested.
  const [newChatToken, setNewChatToken] = useState(0)
  const newChatTokenRef = useRef(0)
  const requestNewChat = useCallback(() => {
    newChatTokenRef.current += 1
    setNewChatToken(t => t + 1)
  }, [])
  // "＋ New chat" from a HOME card — the token can't work across a mount (ChatTab
  // initializes its ref to the current token), so this is a consume-once flag that
  // guarantees a fresh unbound chat even when remount re-bind would adopt one (F5).
  const [pendingFreshChat, setPendingFreshChat] = useState(false)

  return {
    roomStreamId, conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations,
    handlePinConversation, newChatToken, newChatTokenRef, requestNewChat,
    pendingFreshChat, setPendingFreshChat,
  }
}

export { useRoomConversations }
