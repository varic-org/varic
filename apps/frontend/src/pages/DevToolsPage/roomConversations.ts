// AI Chat's conversation list and its New-chat request, owned by the page so the entry
// seed and ChatTab read the same list.

import { useCallback, useRef, useState } from 'react'
import { devtoolsService } from '../../services'
import type { ChatScope, ConversationSummary } from '../../services/devtoolsService'
import { scopeKey } from '../../services/devtoolsService'

function useRoomConversations(
  /** The project's chats, or the workspace's with no project; null until known. */
  scope: ChatScope | null,
  /** The chat pane is mounted. */
  chatMounted: boolean,
) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  // Whose chats `conversations` holds: it stays the last scope's until this one's list lands.
  const [conversationsFor, setConversationsFor] = useState<ChatScope | null>(null)
  // Which list's fetch has SETTLED (landed or failed): until this one's has, the chat shows
  // skeletons, never "No conversations yet". A failure settles too, so it is never eternal.
  const listKey = scope === null ? null : scopeKey(scope)
  const [settledKey, setSettledKey] = useState<string | null>(null)
  const conversationsLoading = chatMounted && listKey !== null && settledKey !== listKey
  // The list on screen is the current scope's: one that lands after the person moved on is dropped.
  const listKeyRef = useRef(listKey)
  listKeyRef.current = listKey
  const sortConversations = (list: ConversationSummary[]): ConversationSummary[] =>
    [...list].sort((a, b) => {
      if (a.pinned === b.pinned) return new Date(b.latest_activity).getTime() - new Date(a.latest_activity).getTime()
      return a.pinned ? -1 : 1
    })
  // Returns the sorted list (null on skip/error) so the page's entry effect can seed the
  // latest conversation from the SAME fetch.
  const refreshConversations = useCallback(() => {
    if (scope === null || !chatMounted) return Promise.resolve<ConversationSummary[] | null>(null)
    const key = scopeKey(scope)
    return devtoolsService.listConversations(scope)
      .then(list => {
        if (listKeyRef.current !== key) return null
        const sorted = sortConversations(list)
        setConversations(sorted)
        setConversationsFor(scope)
        return sorted
      })
      .catch((): ConversationSummary[] | null => null)
      .finally(() => { if (listKeyRef.current === key) setSettledKey(key) })
  }, [scope, chatMounted])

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

  // New chat: a token ChatTab consumes (it owns the reset). The ref shadows the token
  // synchronously so the entry seed sees a claim made while its fetch was in flight.
  const [newChatToken, setNewChatToken] = useState(0)
  const newChatTokenRef = useRef(0)
  const requestNewChat = useCallback(() => {
    newChatTokenRef.current += 1
    setNewChatToken(t => t + 1)
  }, [])
  return {
    conversations, conversationsFor, conversationsLoading, setConversations, refreshConversations,
    handlePinConversation, newChatToken, newChatTokenRef, requestNewChat,
  }
}

export { useRoomConversations }
