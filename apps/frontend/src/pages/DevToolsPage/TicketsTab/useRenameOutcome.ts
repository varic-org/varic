import { useCallback, useEffect, useRef, useState } from 'react'
import type { TicketRow } from '../../../services/devtoolsService'
import { renameOutcome } from './deliveryFailure'

interface Sent {
  ticketId: string
  name: string
  pattern: string | null
  /** The board has shown this push in progress, so a row without it now is an answer. */
  seen: boolean
}

/**
 * A "Push under a different name" outlives the editor that sent it: the runner answers
 * whenever it does, and the board's own refresh brings the rows back. This remembers what
 * was sent per Workstream and says once how it ended — the panel's live line, and a toast
 * for the success.
 */
export function useRenameOutcome(tickets: TicketRow[], onDelivered: (message: string) => void) {
  const sent = useRef(new Map<number, Sent>())
  const [lines, setLines] = useState<Record<number, string>>({})
  const deliveredRef = useRef(onDelivered)
  deliveredRef.current = onDelivered

  const remember = useCallback((streamId: number, ticketId: string, name: string, pattern: string | null) => {
    sent.current.set(streamId, { ticketId, name, pattern, seen: false })
    setLines(l => ({ ...l, [streamId]: `Pushing as ${name}…` }))
  }, [])

  useEffect(() => {
    sent.current.forEach((s, streamId) => {
      const t = tickets.find(x => x.id === s.ticketId)
      if (!t) return
      if (t.delivery_pending_name) { s.seen = true; return }
      const out = renameOutcome(s.name, t, s.pattern)
      // A row from before the send says nothing about it yet.
      if (!out || (!out.message && !s.seen)) return
      sent.current.delete(streamId)
      setLines(l => ({ ...l, [streamId]: out.message }))
      if (out.ok) deliveredRef.current(out.message)
    })
  }, [tickets])

  return { lines, remember }
}
