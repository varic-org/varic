// The part of a long chat each turn sends: what came last, and always the person's first request, the
// last draft and the Slack channel they picked. Pure, so the node tests run it.
import type { DraftMessage } from '../../../../services/agentsDraftService'
import type { AiMessage } from './useAiCreate'

// Under the server's own limits (schemas/agents_draft.py): 40 messages of 70 000 characters.
const MOST = 30
const ROOM = 120_000
const LONGEST = 64_000

const isAnswer = (m: AiMessage) => m.role === 'user' && m.text.includes('```varic-answers')
const lastOf = (list: AiMessage[], is: (m: AiMessage) => boolean) => list.reduce((at, m, i) => is(m) ? i : at, -1)

export function recent(list: AiMessage[]): DraftMessage[] {
  const keep = new Set<number>()
  let room = ROOM
  // An answer is read against the reply that asked it: the two go together.
  const turn = (i: number) => [i, ...(isAnswer(list[i]) ? [i - 1] : [])].filter(j => j >= 0 && !keep.has(j))
  const add = (at: number[]) => at.forEach(i => { keep.add(i); room -= list[i].text.length })
  const last = list.length - 1
  for (const i of [last, 0, lastOf(list, m => m.role === 'assistant' && !!m.reply.draft), lastOf(list, m => isAnswer(m) && /"channel"\s*:/.test(m.text))])
    if (i >= 0) add(turn(i))
  for (let i = last - 1; i > 0 && keep.size < MOST; i--) {
    const next = turn(i)
    if (next.reduce((n, j) => n + list[j].text.length, 0) > room) break
    add(next)
  }
  return list.filter((_, i) => keep.has(i)).map(m => ({ role: m.role, text: m.text.slice(0, LONGEST) }))
}
