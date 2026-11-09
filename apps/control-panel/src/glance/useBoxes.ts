import { useEffect, useRef, useState } from 'react'
import type { BoxFleet, HostWorkRow } from '@varic/shared'
import { client, POLL_MS } from './opsClient'

export interface BoxesState {
  boxFleet: BoxFleet | null
  work: HostWorkRow[]
  lastSuccessAt: number | null
  pollFailed: boolean
  paused: boolean
  setPaused: (paused: boolean) => void
  refresh: () => Promise<void>
}

/** The glance page's poll. A failed poll keeps the last good answer and marks the banner stale. */
export function useBoxes(): BoxesState {
  const [boxFleet, setBoxFleet] = useState<BoxFleet | null>(null)
  const [work, setWork] = useState<HostWorkRow[]>([])
  const [lastSuccessAt, setLastSuccessAt] = useState<number | null>(null)
  const [pollFailed, setPollFailed] = useState(false)
  const [paused, setPaused] = useState(false)
  const alive = useRef(true)
  const timerRef = useRef<number>()

  const refresh = async () => {
    try {
      const [b, w] = await Promise.all([client.boxes(), client.hostWork()])
      if (!alive.current) return
      setBoxFleet(b)
      setWork(w)
      setLastSuccessAt(Date.now())
      setPollFailed(false)
    } catch {
      if (alive.current) setPollFailed(true)
    }
  }

  useEffect(() => {
    alive.current = true
    let current = true
    const poll = async () => {
      await refresh()
      if (!current || paused) return
      window.clearTimeout(timerRef.current)
      timerRef.current = window.setTimeout(poll, POLL_MS)
    }
    poll()
    return () => {
      current = false
      alive.current = false
      window.clearTimeout(timerRef.current)
    }
  }, [paused])

  return { boxFleet, work, lastSuccessAt, pollFailed, paused, setPaused, refresh }
}
