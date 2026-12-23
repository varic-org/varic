/**
 * Instruction vs Note only (plan §5.5, spec §7.3) — the control that decides whether an agent
 * writes code.
 *
 * Without this split the agent earnestly attempts "make this look better" and produces a diff
 * nobody asked for. With it, a scribble becomes a note on the pull request and a measurement becomes a
 * change, which is what each of them actually is.
 *
 * THE DEFAULT IS DERIVED, NOT CHOSEN. The mock defaults every area capture to Instruction;
 * this defaults on whether the mark carries a measured fact, because a default is a decision
 * made on the designer's behalf and the only defensible basis for it is evidence.
 */

export type Disposition = 'instruction' | 'note'

export const INSTRUCTION = {
  value: 'instruction' as const,
  title: 'Instruction',
  subtitle: 'becomes a code change',
}

export const NOTE = {
  value: 'note' as const,
  title: 'Note only',
  subtitle: 'goes in the pull request description',
}

export const DISPOSITION_LABEL = 'What should happen to this mark'

export const NO_MEASUREMENT_CAUTION =
  'Nothing on this mark is measured. The agent will be working from your words alone.'

/**
 * Measured → Instruction. Unmeasured → Note only.
 *
 * A scribble with the words "make this look better" must not default to a code change.
 */
export function defaultDisposition(hasMeasurement: boolean): Disposition {
  return hasMeasurement ? 'instruction' : 'note'
}

/**
 * A mark set carries a measurement when ANY mark in it does. A pen stroke contributes
 * nothing; every other mark shape carries an extent the browser measured, so the test is
 * "is there anything here that is not a pen stroke".
 *
 * Only a measurement calls this now, and a measurement makes no pen strokes: the `pen` arm is what is
 * left of Draw (removed 2026-10-13), kept because the rule is still the right one for any
 * mark set that carries one.
 */
export function marksAreMeasured(marks: Array<{ kind: string }>): boolean {
  return marks.some((mark) => mark.kind !== 'pen')
}

/**
 * A region's evidence is the elements under it, not its own rectangle — every region has a
 * rectangle, so a rectangle cannot distinguish an evidenced region from an empty one.
 */
export function regionIsMeasured(elementCount: number): boolean {
  return elementCount > 0
}

/**
 * Said BEFORE the click, not after. It is not a blocker — choosing Instruction on an
 * unmeasured mark is the designer's call — but they make it knowing.
 */
export function cautionFor(disposition: Disposition, hasMeasurement: boolean): string | null {
  if (disposition === 'instruction' && !hasMeasurement) return NO_MEASUREMENT_CAUTION
  return null
}
