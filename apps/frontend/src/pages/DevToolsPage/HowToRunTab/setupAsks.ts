// The questions a setup run puts to the person, as the thread holds them: open, answered
// (folded back), or withdrawn when the run finished or stopped. Split from `setupThread.ts`
// at the 500-line wall; same rules — a React-free leaf with type-only imports from the
// thread, so the node test runner executes the real code.
import type { FoldBackRow } from '../ChatTab/messages'
import type { SetupAsk, SetupFrame } from '../../../services/devtoolsService/setupTypes'
import type { Message, ThreadState } from './setupThread'
import { LOGIN_DONT, isRegistryLogin, runtimeDont } from './setupCopy'

/** How many trace rows exist: where a message said now sits. */
export const rowCount = (s: Pick<ThreadState, 'steps' | 'retries'>) => s.steps.length + s.retries.length

/** The server emits `needs_you` with ONE `ask`; the terminal frame carries `asks`. Both
 *  shapes reach here, and a question dropped because it arrived in the singular is a
 *  question nobody is ever asked. */
export function asksOf(frame: SetupFrame): SetupAsk[] {
  if (frame.asks) return frame.asks
  return frame.ask ? [frame.ask] : []
}

/** Asks by id, so a question the stream and the status both carry is asked once. */
export function mergeAsks(have: SetupAsk[], more: SetupAsk[]): SetupAsk[] {
  const out = have.slice()
  for (const a of more) if (!a.id || !out.some(o => o.id === a.id)) out.push(a)
  return out
}

const SECRET_MASK = '••••••••'

/** A permission card Auto answered when they switched to it (`setup_engine.inbox.AUTO_YES`). */
export const AUTO_YES = 'yes (Auto)'

/** The answer as the fold-back says it. A secret is dots, always: the fold-back is the one
 *  place a value would otherwise sit quoted in plain sight, forever. */
export function foldOf(ask: SetupAsk, value: unknown): FoldBackRow {
  const v = String(value ?? '')
  const answer = ask.kind === 'secret'
    ? SECRET_MASK
    : ask.kind !== 'permission'
      ? v
      : v === AUTO_YES
        ? 'Yes (Auto)'
        : /^(yes|allow|y|ok|true)$/i.test(v) ? 'Allow' : isRegistryLogin(ask) ? LOGIN_DONT : runtimeDont(ask) ?? 'Don’t, find another way'
  return { key: ask.id ?? ask.name ?? v, question: ask.question || ask.name || '', answer, skipped: !v }
}

/** Ask `id` answered: it leaves the open list and folds back. Idempotent — the tab's own
 *  answer and the server's `answered` echo of it are one answer. */
export function answerThread(state: ThreadState, id: string, value: unknown): ThreadState {
  const ask = state.asks.find(a => a.id === id)
  if (!ask) return state
  const asks = state.asks.filter(a => a.id !== id)
  const fold = foldOf(ask, value)
  const said: Message = { kind: 'answer', text: fold.question, answer: fold.answer, key: fold.key, at: rowCount(state) }
  return {
    ...state,
    asks,
    folds: [...state.folds, fold],
    messages: [...state.messages, said],
    phase: state.phase === 'needs-you' && !asks.length ? 'running' : state.phase,
  }
}

/** Ask `id` withdrawn unanswered (`ask_closed`): the run finished or stopped, so nothing is
 *  left "Waiting for your answer" (R439). It leaves the open list and folds back as nothing. */
export function closeAsk(state: ThreadState, id: string): ThreadState {
  const asks = state.asks.filter(a => a.id !== id)
  if (asks.length === state.asks.length) return state
  return {
    ...state,
    asks,
    closedAsks: state.closedAsks + 1,
    phase: state.phase === 'needs-you' && !asks.length ? 'done' : state.phase,
  }
}
