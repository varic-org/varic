import type { AgentStep } from '../../../services/agentsLocalTypes'

export function payloadText(payload: unknown): string {
  if (typeof payload === 'string') return payload
  if (payload && typeof payload === 'object') {
    for (const key of ['text', 'delta', 'message', 'content', 'output']) {
      const value = (payload as Record<string, unknown>)[key]
      if (typeof value === 'string') return value
    }
  }
  return JSON.stringify(payload, null, 2) ?? ''
}

export const stepCount = (n: number) => `${n} ${n === 1 ? 'step' : 'steps'}`

export function elapsed(start: string | null, end?: string | null): string {
  if (!start) return ''
  const seconds = Math.max(0, ((end ? new Date(end).getTime() : Date.now()) - new Date(start).getTime()) / 1000)
  return seconds < 60 ? `${Number(seconds.toFixed(1))}s` : `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`
}

export function pairSteps(steps: AgentStep[], finalText: string) {
  const used = new Set<number>()
  const results = new Map<number, AgentStep>()
  for (const step of steps) {
    if (step.kind !== 'tool_call') continue
    const id = (step.payload as { id?: string })?.id
    const result = steps.find(s => s.seq > step.seq && s.kind === 'tool_result' && !used.has(s.id)
      && (id ? (s.payload as { id?: string })?.id === id : s.name === step.name))
    if (result) { used.add(result.id); results.set(step.id, result) }
  }
  return steps.filter(s => !used.has(s.id) && !(s.kind === 'model_text' && payloadText(s.payload) === finalText))
    .map(step => ({ step, result: results.get(step.id), next: steps[steps.indexOf(step) + 1] }))
}
