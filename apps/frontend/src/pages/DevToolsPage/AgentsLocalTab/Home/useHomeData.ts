// What Home reads beyond the agent list: each own agent's last 7 days (one usage call per agent,
// USAGE_AT_ONCE at a time, read again only when its last finished run changes, retried while it
// fails), the logins of each place they run (for "Can't run"), and the steps of each running turn
// (for "Now · step N" and "Needs approval"), polled on a timer. Every effect keys on strings, never on the array, so a
// re-render alone reads nothing.
import { useEffect, useRef, useState } from 'react'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentProvider, AgentStep, AgentUsageReport, LocalAgent } from '../../../../services/agentsLocalTypes'
import { forget, fresh, peek } from '../agentsCache'
import { agentKey, agentScope, providersKey, scopeKey } from '../agentScope'
import { isActive } from '../turnPolling'

const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone
export const STEPS_POLL = 5000
export const USAGE_RETRY = 15000
export const USAGE_AT_ONCE = 4
const settledMark = (a: LocalAgent) => a.last_turn && !isActive(a.last_turn.status) ? `${a.last_turn.id}:${a.last_turn.status}` : ''
const running = (a: LocalAgent) => a.working > 0 && a.last_turn?.status === 'running' ? a.last_turn.id : null

export function useHomeData(agents: LocalAgent[]) {
  const [usage, setUsage] = useState<Record<number, AgentUsageReport>>(() =>
    Object.fromEntries(agents.flatMap(a => { const u = peek<AgentUsageReport>(agentKey('usage7', a)); return u ? [[a.id, u]] : [] })))
  const [providers, setProviders] = useState<Record<string, AgentProvider[]>>({})
  const [steps, setSteps] = useState<Record<number, AgentStep[]>>({})
  const [retry, setRetry] = useState(0)
  const seen = useRef(new Map<string, string>())
  const latest = useRef(agents)
  latest.current = agents

  const usageWanted = agents.map(a => `${agentKey('usage7', a)}=${settledMark(a)}`).join(',')
  useEffect(() => {
    let live = true
    let timer: number | undefined
    const todo = latest.current.filter(a => seen.current.get(agentKey('usage7', a)) !== settledMark(a))
    const next = (): Promise<void> | undefined => {
      const a = live ? todo.shift() : undefined
      if (!a) return
      const key = agentKey('usage7', a), mark = settledMark(a)
      return fresh(key, () => service.usage(a.id, 7, TZ)).then(u => {
        seen.current.set(key, mark)
        setUsage(m => m[a.id] === u ? m : { ...m, [a.id]: u })
      }).catch(() => {
        if (live && timer === undefined) timer = window.setTimeout(() => setRetry(n => n + 1), USAGE_RETRY)
      }).then(next)
    }
    for (let i = 0; i < USAGE_AT_ONCE; i++) void next()
    return () => { live = false; window.clearTimeout(timer) }
  }, [usageWanted, retry])

  const scopeKeys = [...new Set(agents.map(a => scopeKey(agentScope(a))))].join(',')
  useEffect(() => {
    let live = true
    const scopes = new Map(latest.current.map(a => { const s = agentScope(a); return [scopeKey(s), s] as const }))
    for (const [key, scope] of scopes) {
      const cached = peek<AgentProvider[]>(providersKey(scope))
      if (cached) setProviders(m => m[key] === cached ? m : { ...m, [key]: cached })
      fresh(providersKey(scope), () => service.providers(scope)).then(ps => { if (live) setProviders(m => ({ ...m, [key]: ps })) }).catch(() => {})
    }
    return () => { live = false }
  }, [scopeKeys])

  // `<agent id>=<turn id>=<cache key>`; a turn's entry is dropped once it no longer runs.
  const runningKey = agents.flatMap(a => { const t = running(a); return t ? [`${a.id}=${t}=${agentKey(`home-steps:${t}`, a)}`] : [] }).join(',')
  const polled = useRef<string[]>([])
  useEffect(() => {
    const pairs = runningKey ? runningKey.split(',').map(p => p.split('=')) : []
    const keys = pairs.map(p => p[2])
    for (const k of polled.current) if (!keys.includes(k)) forget(k)
    polled.current = keys
    if (!pairs.length) return
    let live = true
    const poll = () => { for (const [id, turn, key] of pairs) fresh(key, () => service.getSteps(Number(turn), 0))
      .then(r => { if (live) setSteps(m => ({ ...m, [id]: r.steps })) }).catch(() => {}) }
    poll()
    const timer = window.setInterval(poll, STEPS_POLL)
    return () => { live = false; window.clearInterval(timer) }
  }, [runningKey])

  return {
    usage,
    providersOf: (a: LocalAgent) => providers[scopeKey(agentScope(a))] ?? null,
    stepsOf: (a: LocalAgent) => running(a) ? steps[a.id] : undefined,
  }
}
