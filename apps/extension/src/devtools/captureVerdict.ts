import { GEOMETRY_FALSE_POSITIVE_NOTE, invisibleRouteWarning } from './pixelWitness'
import type { PixelWitness } from './pixelWitness'
import type { ReadabilityReport } from './readabilityReport'

/**
 * What the panel says after a Capture, decided in one place.
 *
 * The rule this file exists to enforce: **"nothing changed" is a claim, and we are only
 * entitled to make it when we could actually see.** With 31% of production sheets unreadable
 * and whole sites at zero, the naive reading of an empty diff is wrong often enough to be the
 * main path. So an empty diff resolves to one of THREE different answers depending on what we
 * were able to look at, and only one of them is "nothing changed".
 */

export type VerdictKind =
  | 'changes'
  | 'nothing_changed'
  | 'blind'
  | 'invisible_route'

export interface CaptureVerdict {
  kind: VerdictKind
  headline: string
  body: string
  /** The action offered. R6: every failure ends in something to press. */
  action: string | null
  /** Copied onto the packet so the resolver knows what this capture could not see. */
  caveats: string[]
}

export interface VerdictInput {
  change_count: number
  readability: ReadabilityReport
  witness: PixelWitness
}

/**
 * The list of things THIS capture could not see, and nothing else.
 *
 * A STALE CAVEAT IS WORSE THAN NO CAVEAT. Until the pixel witness existed, every capture
 * carried "the change detector is blind to: color, background-color, opacity, box-shadow…",
 * which was true of the geometry witness and is FALSE of a screenshot diff. A list that is
 * wrong on most captures is a list a reviewer learns to skip, which costs us the entries that
 * are still genuinely blind. So the caveats are derived per capture from the instrument that
 * actually answered: the repaint blindness ships only when pixels could not be compared, and
 * what remains under a working pixel diff is narrower and different in kind — we can see THAT
 * the page changed, not always WHAT changed.
 */
function caveatsFor(input: VerdictInput): string[] {
  const out: string[] = []
  if (input.readability.unreadable > 0) {
    out.push(
      `${input.readability.unreadable} of ${input.readability.total} stylesheets could not be read`,
    )
  }
  if (input.witness.method === 'pixels') {
    out.push(`seen in the pixels but not identifiable: ${input.witness.blind_to.join('; ')}`)
  } else if (input.witness.method === 'geometry') {
    out.push(
      `no pixel diff for this capture: ${input.witness.bitmap_unavailable_reason ?? 'unavailable'}`,
    )
    out.push(`the change detector is blind to: ${input.witness.blind_to.join(', ')}`)
  } else {
    out.push('no change detector could run for this capture')
  }
  return out
}

/**
 * WE CANNOT SEE A RULE THAT DID NOT EXIST AT BASELINE TIME. The diff is keyed on rules we
 * snapshotted; a rule created with DevTools' `+` button has no "before", so it appears in
 * neither half of the comparison and the capture is honestly, uselessly empty.
 */
const PLUS_BUTTON =
  " If you added a rule with DevTools' + button, we cannot see it — edit an existing value instead."

export function verdictFor(input: VerdictInput): CaptureVerdict {
  const caveats = caveatsFor(input)
  if (input.change_count > 0) {
    const n = input.change_count
    return {
      kind: 'changes',
      headline: `Captured ${n} change${n === 1 ? '' : 's'}.`,
      // §6.4 said out loud, every time, because the alternative is a designer who captures
      // three times and expects three sets of changes.
      body: 'Keep tweaking and capture again — it replaces, never stacks.',
      action: null,
      caveats,
    }
  }
  // Empty diff. Which of the three is it?
  if (input.readability.level === 'none') {
    return {
      kind: 'blind',
      headline: 'We could not read this page\'s CSS at all.',
      body: input.readability.after,
      action: 'Capture a region',
      caveats,
    }
  }
  if (input.witness.moved) {
    return {
      kind: 'invisible_route',
      headline: 'The page changed in a way we cannot read.',
      body: `${invisibleRouteWarning(input.witness)} ${GEOMETRY_FALSE_POSITIVE_NOTE}`,
      action: 'Capture a region',
      caveats,
    }
  }
  return {
    kind: 'nothing_changed',
    headline: 'Nothing changed.',
    // ON BOTH BRANCHES, because the mistake it names produces "nothing changed" whatever the
    // readability was. This is §2's steer, and CAPTURE_SPEC §5.6 called it load-bearing and
    // said it must not be cut for length — it lived in the DevTools card's idle body until the
    // card became a button on 2026-08-26 and the body went with it. The verdict is the better
    // home anyway: a warning about a mistake, printed at the moment the mistake has just
    // silently happened, beats the same sentence printed before anyone could have made it.
    body:
      (input.readability.level === 'all'
        ? 'Every value you touched is back where it started, and every stylesheet on this page ' +
          'was readable — so this is a real answer, not a blind spot.'
        : `${input.readability.after} Nothing changed in the ones we could read.`) + PLUS_BUTTON,
    action: null,
    caveats,
  }
}
