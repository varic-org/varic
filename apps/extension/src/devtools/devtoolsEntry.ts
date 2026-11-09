import { addEntry, internTarget } from '../packet/packetDraft'
import { changedProperties, describeChange } from './declarationDiff'
import { steeringWasInformed } from './stylingSystem'
import type { DeclarationDiff } from './declarationDiff'
import type { PacketDraft } from '../packet/packetDraft'
import type { EntryIntent, PacketEntry } from '../types/packet'
import type { ScopeSignal } from './scopeSignal'
import type { Steering } from './stylingSystem'
import type { TargetCapture } from '../types/target'

/**
 * A captured DevTools edit becomes ONE entry, through the SAME `internTarget` + `addEntry`
 * path a pick takes. There is deliberately no second packet builder and no second element
 * representation (§6.3): an element the designer hand-picked and then also hit with a rule edit
 * is one target with two entries, and that only holds if both go through the same intern.
 *
 * `mode` is `'devtools_capture'` and stays that string — the wire vocabulary is asserted equal
 * to the backend's KNOWN_MODES by `manifestPolicy.test.ts`, and the two drifted once already,
 * silently, because open payloads never 400.
 */

export interface DevtoolsBlast {
  matched_count: number
  captures: TargetCapture[]
  truncated: boolean
  dropped: number
  unqueryable: boolean
}

export interface DevtoolsSubmission {
  /** Stable across captures. The key supersede semantics hang on — see `captureRun.ts`. */
  signature: string
  selector: string
  /** Absent for an inline edit: there is no stylesheet involved. */
  sheet?: string
  diff: DeclarationDiff
  blast: DevtoolsBlast
  scope: ScopeSignal
  steering: Steering
  note?: string
  supersedes?: string
}

function intentOf(sub: DevtoolsSubmission): EntryIntent {
  return {
    kind: 'style_diff',
    source: sub.scope.source,
    selector: sub.selector,
    ...(sub.sheet === undefined ? {} : { sheet: sub.sheet }),
    signature: sub.signature,
    // AUTHORED first — the resolver has to find `padding` in source, not four longhands that
    // appear nowhere in it. The expansion rides alongside so a shorthand edit is still
    // comparable with a per-side one.
    declarations: sub.diff.authored,
    effective: sub.diff.effective,
    properties: changedProperties(sub.diff),
    summary: sub.diff.authored.map(describeChange),
    scope: {
      applies_to: sub.scope.applies_to,
      verdict: sub.scope.verdict,
      matched_count: sub.scope.matched_count,
      captured_count: sub.scope.captured_count,
      // The browser answered local-vs-global for free (§6.5). Recording WHICH observation
      // answered it means the resolver never has to re-derive it from the shape of the entry.
      observed: sub.scope.source === 'inline' ? 'inline_style_changed' : 'rule_changed',
      truncated: sub.blast.truncated,
      dropped: sub.blast.dropped,
      unqueryable: sub.blast.unqueryable,
    },
    styling_system: {
      system: sub.steering.system,
      informed: steeringWasInformed(sub.steering.system),
      steer: sub.steering.steer,
      selector_value: sub.steering.selector_value,
      ...(sub.steering.warning === null ? {} : { warning: sub.steering.warning }),
    },
    units: 'css-px',
  }
}

export function addDevtoolsEntry(draft: PacketDraft, sub: DevtoolsSubmission): PacketEntry {
  return addEntry(draft, {
    mode: 'devtools_capture',
    targets: sub.blast.captures.map((capture) => internTarget(draft, capture)),
    note: sub.note,
    supersedes: sub.supersedes,
    intent: intentOf(sub),
  })
}

/**
 * THE TOMBSTONE, and it is not optional.
 *
 * §6.4 says re-capture supersedes rather than appends, and the packet's `supersedes` expresses
 * that — for a change that is STILL THERE. It cannot express a change that is GONE. A designer
 * who sets padding 16 -> 24, captures, then sets it back to 16 and captures again leaves the
 * first entry sitting in `activeEntries` with nothing superseding it, and the pull request
 * changes a value the designer deliberately put back. The packet is a STATE, so deletion needs
 * a record: an entry that supersedes the old one and says the change reverted.
 */
export interface RevertedSubmission {
  signature: string
  selector: string
  supersedes: string
  source: ScopeSignal['source']
}

export function addRevertedEntry(draft: PacketDraft, sub: RevertedSubmission): PacketEntry {
  return addEntry(draft, {
    mode: 'devtools_capture',
    targets: [],
    supersedes: sub.supersedes,
    intent: {
      kind: 'style_diff',
      source: sub.source,
      selector: sub.selector,
      signature: sub.signature,
      declarations: [],
      // The flag a consumer branches on. An empty `declarations` alone would read like a
      // capture that failed rather than one that found the value back where it started.
      reverted: true,
      units: 'css-px',
    },
  })
}
