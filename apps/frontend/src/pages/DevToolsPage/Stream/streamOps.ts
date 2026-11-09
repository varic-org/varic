// Stream lifecycle around the list the shell already holds: the merge-op poll, the
// ship-complete toast, the dismissed-shipped set, and the busy/error toasts every stream
// action shares. General → stream promotion left with the promote row: General chat
// creates nothing (docs/private/GENERAL_CHAT_SPLIT_PLAN.md §2).
//
// Bodies are the pre-split code from DevToolsPage, unchanged. The hook is called at the
// exact point the component declared the merge-op poll effect, so both effects inside it
// keep their original position in the effect order.

import { useCallback, useEffect, useRef, useState } from 'react'
import type { Stream } from '../../../services/devtoolsService'

function useStreamOps({
  streams, fetchStreams, selectedStream, selectGeneral,
}: {
  streams: Stream[]
  fetchStreams: () => void
  selectedStream: 'general' | number | null
  selectGeneral: () => void
}) {
  // Poll while a merge-op is in flight so the UI observes syncing→idle / shipping→shipped LIVE.
  // Without this the strip fetches once and streamAction re-fetches immediately after the click —
  // too early to catch the async runner merge-op, so ship froze on "Shipping…" (dogfood F23).
  useEffect(() => {
    if (!streams.some(s => s.merge_state === 'syncing' || s.merge_state === 'shipping' || s.merge_state === 'delivering')) return
    const t = setInterval(fetchStreams, 3000)
    return () => clearInterval(t)
  }, [streams, fetchStreams])

  // Ship-complete feedback (F23): toast when a stream flips shipping → shipped.
  const prevStreamStates = useRef<Map<number, string>>(new Map())
  const [shipToast, setShipToast] = useState<string | null>(null)
  useEffect(() => {
    for (const s of streams) {
      if (prevStreamStates.current.get(s.id) === 'shipping' && s.merge_state === 'shipped') {
        setShipToast(s.ship_note ? `✓ “${s.name}”: ${s.ship_note}` : `✓ “${s.name}” shipped to main`)
      }
    }
    prevStreamStates.current = new Map(streams.map(s => [s.id, s.merge_state]))
  }, [streams])
  useEffect(() => {
    if (!shipToast) return
    const t = setTimeout(() => setShipToast(null), 6000)
    return () => clearTimeout(t)
  }, [shipToast])

  // Shipped streams stay listed with a "✓ Shipped" marker; the user dismisses them (local, per-project).
  const [dismissedShipped, setDismissedShipped] = useState<Set<number>>(() => {
    try { return new Set<number>(JSON.parse(localStorage.getItem('dismissed-shipped') || '[]')) }
    catch { return new Set<number>() }
  })
  const dismissShipped = (id: number) => {
    setDismissedShipped(prev => {
      const next = new Set(prev); next.add(id)
      localStorage.setItem('dismissed-shipped', JSON.stringify([...next]))
      return next
    })
    if (selectedStream === id) selectGeneral()
  }
  const visibleStreams = streams.filter(s => !(s.merge_state === 'shipped' && dismissedShipped.has(s.id)))
  const [streamBusy, setStreamBusy] = useState(false)
  // F8: which stream's "where's the code" info modal is open (by stream object).
  const [infoStream, setInfoStream] = useState<Stream | null>(null)
  // Stream-action failures surface in a styled toast (same pattern as ChatTab's
  // rename toast: fixed bottom-right, dismiss X, no auto-dismiss) — never a native alert.
  const [actionError, setActionError] = useState<string | null>(null)
  const streamAction = useCallback((fn: Promise<Stream>) => {
    setStreamBusy(true)
    fn.then(() => fetchStreams())
      .catch((e: { response?: { data?: { detail?: string } } }) => setActionError(e?.response?.data?.detail ?? 'Action failed'))
      .finally(() => setStreamBusy(false))
  }, [fetchStreams])

  return {
    shipToast, dismissShipped, visibleStreams, streamBusy, infoStream, setInfoStream,
    actionError, setActionError, streamAction,
  }
}

export { useStreamOps }
