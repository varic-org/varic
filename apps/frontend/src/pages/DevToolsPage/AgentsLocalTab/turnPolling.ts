import type { AgentSteps, AgentTurn } from '../../../services/agentsLocalTypes'

export function isActive(status?: string): boolean {
  return status === 'queued' || status === 'running'
}

interface TurnReader {
  getSteps: (id: number, after: number) => Promise<AgentSteps>
  getTurn: (id: number) => Promise<AgentTurn>
}

interface TurnObserver {
  batch: (batch: AgentSteps, turn: AgentTurn) => void
  error: (error: unknown) => void
  settled: () => void
}

export function pollTurn(
  id: number, reader: TurnReader, observer: TurnObserver,
  schedule: (next: () => void) => () => void,
): () => void {
  let live = true
  let cursor = 0
  let cancelTimer: (() => void) | undefined
  const poll = async () => {
    try {
      const batch = await reader.getSteps(id, cursor)
      if (!live) return
      const turn = await reader.getTurn(id)
      if (!live) return
      observer.batch(batch, turn)
      cursor = Math.max(cursor, ...batch.steps.map(step => step.seq))
      if (isActive(batch.turn_status)) cancelTimer = schedule(() => void poll())
      else observer.settled()
    } catch (error) {
      if (!live) return
      observer.error(error)
      cancelTimer = schedule(() => void poll())
    }
  }
  void poll()
  return () => { live = false; cancelTimer?.() }
}
