// The workspace's triggers as every part of the Agents page reads them. A switch counts from the
// press, not from the save, so nothing on the page acts on a trigger the person just turned off.
import { useCallback, useEffect, useRef, useState } from 'react'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import type { AgentTrigger } from '../../../services/agentsTriggerTypes'
import { latestFailures } from './triggerPresentation'

const POLL_MS = 5000

export function useTriggers(workspaceId: number | null | undefined) {
  const [rows, setRows] = useState<AgentTrigger[] | null>(null)
  const [failed, setFailed] = useState(new Set<number>())
  const [flipped, setFlipped] = useState<Record<number, boolean>>({})
  const shown = useRef(workspaceId)
  shown.current = workspaceId
  // Reads are numbered: one asked for before a newer answer or a save says what was, not what is.
  const asked = useRef(0), settled = useRef(0)
  const refresh = useCallback(async () => {
    const read = ++asked.current
    try {
      const [list, fires] = await Promise.all([service.list(workspaceId), service.fires(workspaceId)])
      if (shown.current !== workspaceId || read <= settled.current) return
      settled.current = read
      setRows(list); setFailed(latestFailures(fires))
    } catch { }
  }, [workspaceId])
  useEffect(() => { void refresh(); const timer = window.setInterval(() => void refresh(), POLL_MS); return () => window.clearInterval(timer) }, [refresh])
  /** Turn a trigger on or off. Refused, it goes back and this throws. */
  const flip = useCallback(async (id: number, enabled: boolean) => {
    setFlipped(f => ({ ...f, [id]: enabled }))
    try {
      const saved = await service.update(id, { enabled })
      settled.current = asked.current
      setRows(ts => ts && ts.map(t => t.id === id ? saved : t))
    } finally {
      setFlipped(({ [id]: now, ...rest }) => now === undefined || now === enabled ? rest : { ...rest, [id]: now })
    }
  }, [])
  const triggers = rows && rows.map(t => t.id in flipped ? { ...t, enabled: flipped[t.id] } : t)
  return { triggers, failed, refresh, flip }
}
