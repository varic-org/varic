import type { RulebookOut } from '../../services/devtoolsService'

// What the rulebook's System tab says about a scan, and whether the button can be pressed.
//
// The bug this replaces: `pending` and `scanning` were one boolean, so a row that no runner
// could ever claim rendered "⟳ Rescanning…" beside "Click 'Generate again' to scan" with
// that button disabled. Projects 45 and 47 said that for two days. Both halves were false.
//
// Three rules, and they are the whole module:
//
//   1. THE SPINNER IS A CLAIM. It means work is in flight right now, and `pending` means
//      precisely that nothing is. Only `scanning`, or a rescan this browser has just posted
//      and not yet heard back from, may spin.
//   2. THE BODY IS PER-STATE. A fixed sentence beside a variable button is how "press
//      Generate again" ended up printed next to a dead control. The sentence naming the
//      button exists only in the states where the button is pressable.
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
  /** Shown where `system_md` is empty. Never names a control this state has disabled. */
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
      ? { chip, chipTone: 'muted', body: "This scan hasn't started. Generate again queues it afresh.", canRescan: true, showSpinner: false }
      : { chip, chipTone: 'muted', body: "This scan hasn't started yet.", canRescan: false, showSpinner: false }
  }
  return { chip, chipTone: 'muted', body: 'No auto-generated rules yet. Generate again scans the repo.', canRescan: true, showSpinner: false }
}
