import api from './axios'
import type { AgentSteps, AgentTurn } from './agentsLocalTypes'

export interface TurnStreamHandlers {
  steps: (page: AgentSteps) => void
  live: (text: string) => void
  done: (turn: AgentTurn) => void
  error: (error: unknown) => void
}

export function streamTurn(turnId: number, after: number, on: TurnStreamHandlers): () => void {
  const controller = new AbortController()
  fetch(`${api.defaults.baseURL}/api/agents/turns/${turnId}/stream/?after=${after}`, {
    credentials: 'include', signal: controller.signal,
  }).then(async res => {
    if (!res.ok || !res.body) throw new Error(`The turn stream answered ${res.status}.`)
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let settled = false
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      for (let end = buffer.indexOf('\n\n'); end >= 0; end = buffer.indexOf('\n\n')) {
        const block = buffer.slice(0, end)
        buffer = buffer.slice(end + 2)
        const name = /^event: (.*)$/m.exec(block)?.[1]
        const data = /^data: (.*)$/m.exec(block)?.[1]
        if (!name || data === undefined) continue  // a heartbeat comment
        const body = JSON.parse(data)
        if (name === 'steps') on.steps(body)
        else if (name === 'live') on.live(body.text)
        else if (name === 'done') { settled = true; on.done(body) }
      }
    }
    if (!settled) throw new Error('The turn stream closed before the turn settled.')
  }).catch(error => { if (!controller.signal.aborted) on.error(error) })
  return () => controller.abort()
}
