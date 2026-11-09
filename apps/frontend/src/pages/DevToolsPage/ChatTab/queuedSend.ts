// A send pressed while the conversation's history is still loading. The Send button reads
// enabled through that window, so the press is accepted and held: it leaves when the load
// ends, seeded with the history, instead of being dropped with the text left in the box.

interface QueuedSend {
  /** The conversation the send was pressed in (null = a brand-new chat). */
  conversationId: string | null
}

function sendVerdict({ hasContent, loading, messagesLoading }: {
  hasContent: boolean
  loading: boolean
  messagesLoading: boolean
}): 'send' | 'queue' | 'drop' {
  if (!hasContent || loading) return 'drop'
  return messagesLoading ? 'queue' : 'send'
}

/** Whether a held send goes now: the load is over and the view is still on the
 *  conversation it was pressed in — never into a chat opened while it waited. */
function releasesQueued(
  queued: QueuedSend | null, conversationId: string | null, messagesLoading: boolean,
): boolean {
  return queued !== null && !messagesLoading && queued.conversationId === conversationId
}

export { sendVerdict, releasesQueued }
export type { QueuedSend }
