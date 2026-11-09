import { useCallback, useState } from 'react'
import type { AgentInput, LocalAgent, TurnSettings } from '../../../services/agentsLocalTypes'

export function useTurnSettings(agent: LocalAgent, from?: TurnSettings) {
  const [own, setOwn] = useState<Partial<TurnSettings>>({})
  const value: TurnSettings = {
    model: own.model ?? from?.model ?? agent.model,
    effort: own.effort ?? from?.effort ?? agent.effort,
    tools: own.tools ?? from?.tools ?? agent.tools,
    worktree: own.worktree ?? from?.worktree ?? agent.worktree,
  }
  const update = useCallback(async (patch: Partial<AgentInput>) => {
    const { model, effort, tools, worktree } = patch
    setOwn(o => ({ ...o, ...(model !== undefined && { model }), ...(effort !== undefined && { effort }),
      ...(tools !== undefined && { tools }), ...(worktree !== undefined && { worktree }) }))
  }, [])
  return { value, agent: { ...agent, ...value }, update }
}
