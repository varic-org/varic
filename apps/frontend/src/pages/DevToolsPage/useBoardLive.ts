import { useEffect, useRef } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import type { TicketRow } from '../../services/devtoolsService'
import { devtoolsService } from '../../services'
import { createPoller, hasActive, sameRows, settled } from './boardLive'

/**
 * Keeps a room's tickets current while one is queued or running (boardLive.ts decides when),
 * and calls `onSettled` once each time a ticket leaves those states — however the new rows
 * arrived, a poll or the Refresh button — so what a finished job changes is read again.
 */
export function useBoardLive({
  projectId, enabled, delivering, tickets, setTickets, onSettled,
}: {
  projectId: number | null
  enabled: boolean
  /** A Retry delivery is with the runner: its answer changes cards no ticket status moves for. */
  delivering: boolean
  tickets: TicketRow[]
  setTickets: Dispatch<SetStateAction<TicketRow[]>>
  onSettled: () => void
}) {
  const active = enabled && projectId !== null && (delivering || hasActive(tickets))
  useEffect(() => {
    if (!active || projectId === null) return
    let live = true
    const poller = createPoller(() => devtoolsService.getTickets(projectId, { light: true }).then(next => {
      if (live) setTickets(prev => (sameRows(prev, next) ? prev : next))
    }))
    const sync = () => poller.set(!document.hidden, true)
    poller.set(!document.hidden)
    document.addEventListener('visibilitychange', sync)
    return () => {
      live = false
      poller.stop()
      document.removeEventListener('visibilitychange', sync)
    }
  }, [active, projectId, setTickets])

  const settledRef = useRef(onSettled)
  settledRef.current = onSettled

  // The delivery came back. The stream said so first, which also ends the poll above, so
  // the cards are read once more here: the last poll may have been a moment too early.
  const wasDelivering = useRef(delivering)
  useEffect(() => {
    const ended = wasDelivering.current && !delivering
    wasDelivering.current = delivering
    if (!ended || projectId === null) return
    devtoolsService.getTickets(projectId, { light: true })
      .then(next => { setTickets(prev => (sameRows(prev, next) ? prev : next)); settledRef.current() })
      .catch(() => undefined)
  }, [delivering, projectId, setTickets])

  const prev = useRef<TicketRow[]>(tickets)
  useEffect(() => {
    const done = settled(prev.current, tickets)
    prev.current = tickets
    if (done.length) settledRef.current()
  }, [tickets])
}
