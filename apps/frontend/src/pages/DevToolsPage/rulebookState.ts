import type { RulebookOut } from '../../services/devtoolsService'

// What the Rules page says about a scan, whether Rescan can be pressed, and the size counter.
//
// Three rules:
//
//   1. THE SPINNER IS A CLAIM. It means work is in flight right now, and `pending` means
//      precisely that nothing is. Only `scanning`, or a rescan this browser has just posted
//      and not yet heard back from, may spin.
//   2. THE BODY IS PER-STATE. The sentence naming the button exists only in the states where
//      the button is pressable.
//   3. THE REASON IS THE SERVER'S. `scan_status` is rendered verbatim, never paraphrased and
//      never invented here — and `pending_stale` is server-computed, because the client clock
//      is not the server's and the gate that accepts the press lives there too.
//
// React-free leaf so the node runner executes the real decision.

/** `muted` for every resting state; `accent` only while something is genuinely in flight.
 *  A chip that is always accent stops meaning "active". */
export type ChipTone = 'muted' | 'accent'

export interface RulebookView {
  /** The server's sentence, verbatim. '' when it sent none — render no chip, not an empty one. */
  chip: string
  chipTone: ChipTone
  /** Shown where there are no rules yet. Never names a control this state has disabled. */
  body: string
  canRescan: boolean
  showSpinner: boolean
}

type Row = Pick<RulebookOut, 'scan_state' | 'scan_status' | 'pending_stale'> | null | undefined

export function rulebookView(data: Row, rescanning: boolean): RulebookView {
  const chip = data?.scan_status ?? ''
  if (!data) {
    return { chip: '', chipTone: 'muted', body: 'Loading…', canRescan: false, showSpinner: false }
  }
  if (rescanning || data.scan_state === 'scanning') {
    return { chip, chipTone: 'accent', body: 'Varic is reading the repo now.', canRescan: false, showSpinner: true }
  }
  if (data.scan_state === 'pending') {
    return data.pending_stale
      ? { chip, chipTone: 'muted', body: "This scan hasn't started. Rescan queues it afresh.", canRescan: true, showSpinner: false }
      : { chip, chipTone: 'muted', body: "This scan hasn't started yet.", canRescan: false, showSpinner: false }
  }
  return { chip, chipTone: 'muted', body: 'No rules yet. Rescan reads the project and writes them, or type your own.', canRescan: true, showSpinner: false }
}

export interface RulesCounter {
  label: string
  over: boolean
}

/** "2,140 / 6,000 characters", and whether the text is over the limit the server enforces. */
export function rulesCounter(text: string, limit: number): RulesCounter {
  const n = text.length
  if (!limit) return { label: '', over: false }
  return { label: `${n.toLocaleString('en-US')} / ${limit.toLocaleString('en-US')} characters`, over: n > limit }
}
