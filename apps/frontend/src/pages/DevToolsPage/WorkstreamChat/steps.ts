import type { AgentTurn } from '../../../services/agentsLocalTypes'
import type { StreamBuild } from '../../../services/devtoolsService/streamTypes'

type Turn = Pick<AgentTurn, 'id' | 'source' | 'checkpoint' | 'usage'>

/** The steps that still stand: they changed files, were not undone, and are not an undo. */
export const liveSteps = <T extends Turn>(turns: T[]): T[] =>
  turns.filter(t => t.source !== 'revert' && !!t.checkpoint?.files?.length && t.checkpoint.reverted_by == null)

/** The steps Ship would put on the branch: those made after the commit shipped last (`sha`,
 *  none = never shipped), and each undo since then of a step that was shipped. */
export function unshipped<T extends Turn>(turns: T[], sha?: string): T[] {
  const at = sha ? turns.map(t => t.checkpoint?.after).lastIndexOf(sha) : -1
  const sent = new Set(turns.slice(0, at + 1).map(t => t.id))
  return turns.slice(at + 1).filter(t => !!t.checkpoint?.files?.length
    && (t.source === 'revert' ? sent.has(t.checkpoint.reverts ?? -1) : t.checkpoint.reverted_by == null))
}

export type Busy = StreamBuild['busy']

/** Where shipping stands. `asked`: a revert or ship just requested, which the workstream does not
 *  report yet. A failure is said only once nothing is under way. */
export function shipBar(build: Pick<StreamBuild, 'shipped' | 'busy' | 'error'>, turns: Turn[], asked: Busy = null) {
  const busy = build.busy ?? asked
  const steps = unshipped(turns, build.shipped?.sha).length
  return { busy, steps, done: !!build.shipped && !steps, error: busy ? '' : build.error }
}

/** Why a revert or ship cannot start now ('' = it can): one is under way, or a reply is running. */
export const waitFor = (replying: boolean, busy: Busy) => busy === 'revert' ? 'Wait for the revert to finish'
  : busy === 'ship' ? 'Wait for shipping to finish' : replying ? 'Wait for the running reply to finish' : ''

/** The commit the chat's files stand on: where its newest step ended. '' = no step yet. */
export const tipOf = (turns: Turn[]) => turns.reduce((tip, t) => t.checkpoint?.after ?? tip, '')

/** What the standing steps changed in all; a file two steps touched counts once. */
export function changeTotals(turns: Turn[]) {
  const live = liveSteps(turns)
  return {
    steps: live.length,
    files: new Set(live.flatMap(t => t.checkpoint!.files!.map(f => f.path))).size,
    additions: live.reduce((n, t) => n + (t.checkpoint!.additions ?? 0), 0),
    deletions: live.reduce((n, t) => n + (t.checkpoint!.deletions ?? 0), 0),
  }
}

/** What the whole chat used: every reply counts, undone or not. */
export const usageTotals = (turns: Turn[]) => turns.reduce((sum, t) => ({
  input: sum.input + (t.usage?.input ?? 0), output: sum.output + (t.usage?.output ?? 0), cost: sum.cost + (t.usage?.cost ?? 0),
}), { input: 0, output: 0, cost: 0 })

const tokens = (n: number) => n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)

export const usageLine = ({ input, output, cost }: ReturnType<typeof usageTotals>) => !input && !output ? ''
  : [`${tokens(input)} in`, `${tokens(output)} out`, cost > 0 && `$${cost.toFixed(cost < 0.01 ? 4 : 2)}`].filter(Boolean).join(' · ')

export const filesLabel = (n: number) => `${n} ${n === 1 ? 'file' : 'files'} changed`
