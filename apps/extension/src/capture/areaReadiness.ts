import type { Disposition } from './markIntent'

/**
 * When is an area mark ready to add?
 *
 * ONE RULE, stated once: the designer must have said what should change. An Instruction says
 * it with the stepper or with words; a Note only ever says it with words. A popover per mode,
 * each with its own commit rule, is that many places for this to drift, and the failure mode is silent — a
 * button that enables one mark too early ships a mark nobody can act on.
 */

export const STEP_HELP = 'Step the value — a measurement on its own is a fact, not a change.'
export const WORDS_HELP = 'Say what should change — an instruction with no words is nothing to act on.'
export const NOTE_HELP = 'Write the note — a note with no words is nothing to leave on the PR.'

export interface ReadinessInput {
  disposition: Disposition
  hasWords: boolean
  /** Whether this popover offers a stepper at all — a four-sided inset has no single number
   * to step, and neither does a region. */
  hasStepper: boolean
  stepperMoved: boolean
}

export interface Readiness {
  ready: boolean
  /**
   * Present from the moment the popover opens, never as a toast after the click — a disabled
   * primary with no explanation is a dead end, and teaching by punishment is worse.
   */
  help: string | null
}

export function commitReadiness(input: ReadinessInput): Readiness {
  if (input.disposition === 'note') {
    return input.hasWords ? { ready: true, help: null } : { ready: false, help: NOTE_HELP }
  }
  if (input.hasStepper && input.stepperMoved) return { ready: true, help: null }
  if (input.hasWords) return { ready: true, help: null }
  return { ready: false, help: input.hasStepper ? STEP_HELP : WORDS_HELP }
}
