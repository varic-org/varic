// An agent's Activity: its turns across every chat (newest first) and its last 7 days of usage.
// Only the newest page is polled, faster while one runs and not at all while the window is hidden;
// older pages load on demand and stay below it. Kept in the tab's cache so switching back draws at once.
import { useCallback, useEffect, useRef, useState } from 'react'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentTurn, AgentUsageReport, LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { fresh, peek, remember } from './agentsCache'
import { agentKey } from './agentScope'
import { RUN_CAP } from './runRows'
import { isActive } from './turnPolling'

const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone
/** One row past a page says there is more. */
const PAGE = RUN_CAP + 1

/** The newest page on top of what was loaded below it: kept rows are those older than the page. */
export function mergeNewest(page: AgentTurn[], loaded: AgentTurn[] | null): AgentTurn[] {
  const top = page.slice(0, RUN_CAP)
  if (!loaded || page.length <= RUN_CAP) return top
  const edge = top[top.length - 1].id
  return [...top, ...loaded.filter(t => t.id < edge)]
}

export function useAgentActivity(agent: Pick<LocalAgent, 'id' | 'project_id' | 'workspace_id' | 'box_id'>) {
  const agentId = agent.id
  const turnsKey = agentKey('activity', agent), usageKey = agentKey('usage7', agent)
  const cached = peek<AgentTurn[]>(turnsKey)
  const [all, setAll] = useState(() => cached ? cached.slice(0, RUN_CAP) : null)
  const [more, setMore] = useState(() => !!cached && cached.length > RUN_CAP)
  const [usage, setUsage] = useState(() => peek<AgentUsageReport>(usageKey) ?? null)
  const [error, setError] = useState('')
  const settled = useRef('')
  // Older pages loaded: the poll then keeps them, and `more` follows the last of them.
  const paged = useRef(false)
  // Only the newest read lands: an older poll answering late is dropped.
  const seq = useRef(0)
  /** `now`: after an action, ask again rather than join a poll already on its way. */
  const load = useCallback(async (now = false) => {
    const mine = ++seq.current
    try {
      const read = () => service.agentTurns(agentId, { limit: PAGE })
      const page = now ? await read().then(p => { remember(turnsKey, p); return p }) : await fresh(turnsKey, read)
      if (mine !== seq.current) return
      setAll(rows => mergeNewest(page, paged.current ? rows : null))
      if (!paged.current) setMore(page.length > RUN_CAP)
      setError('')
      // The usage report changes only when a run finishes; marked once it is read.
      const last = page.find(t => !isActive(t.status))
      const mark = `${last?.id ?? ''}:${last?.status ?? ''}`
      if (mark !== settled.current) {
        const read = await fresh(usageKey, () => service.usage(agentId, 7, TZ))
        if (mine !== seq.current) return
        setUsage(read)
        settled.current = mark
      }
    } catch (e) { if (mine === seq.current) setError(extractError(e, 'Could not read its runs.')) }
  }, [agentId, turnsKey, usageKey])
  /** Reads the page below the oldest loaded run; resolves to the ids it added. */
  const loadOlder = useCallback(async (): Promise<number[]> => {
    const oldest = all?.[all.length - 1]
    if (!oldest) return []
    try {
      const page = await service.agentTurns(agentId, { limit: PAGE, before: oldest.id })
      const added = page.slice(0, RUN_CAP)
      paged.current = true
      setAll(rows => [...(rows ?? []), ...added.filter(t => t.id < (rows?.[rows.length - 1]?.id ?? Infinity))])
      setMore(page.length > RUN_CAP)
      setError('')
      return added.map(t => t.id)
    } catch (e) { setError(extractError(e, 'Could not read older runs.')); return [] }
  }, [agentId, all])
  const busy = !!all?.some(t => isActive(t.status))
  useEffect(() => { paged.current = false; void load() }, [load])
  useEffect(() => {
    const timer = window.setInterval(() => { if (!document.hidden) void load() }, busy ? 2000 : 8000)
    const shown = () => { if (!document.hidden) void load() }
    document.addEventListener('visibilitychange', shown)
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', shown) }
  }, [busy, load])
  const reload = useCallback(() => load(true), [load])
  return { turns: all, more, usage, error, reload, loadOlder }
}
