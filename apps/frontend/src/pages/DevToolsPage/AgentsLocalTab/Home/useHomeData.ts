// What Home reads beyond the agent list: the logins of each place they run (for "Can't run"), and the
// steps of each running turn (for "Now · step N" and "Needs approval"), polled on a timer. Every
// effect keys on strings, never on the array, so a re-render alone reads nothing.
import { useEffect, useRef, useState } from 'react'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentProvider, AgentStep, LocalAgent } from '../../../../services/agentsLocalTypes'
import { forget, fresh, peek } from '../agentsCache'
import { agentKey, agentScope, providersKey, scopeKey } from '../agentScope'

export const STEPS_POLL = 5000
const running = (a: LocalAgent) => a.working > 0 && a.last_turn?.status === 'running' ? a.last_turn.id : null

export function useHomeData(agents: LocalAgent[]) {
  const [providers, setProviders] = useState<Record<string, AgentProvider[]>>({})
  const [steps, setSteps] = useState<Record<number, AgentStep[]>>({})
  const latest = useRef(agents)
  latest.current = agents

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
    providersOf: (a: LocalAgent) => providers[scopeKey(agentScope(a))] ?? null,
    stepsOf: (a: LocalAgent) => running(a) ? steps[a.id] : undefined,
  }
}
