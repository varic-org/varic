import { describe, expect, it } from 'vitest'
import { NOTE_HELP, STEP_HELP, WORDS_HELP, commitReadiness } from '../areaReadiness'
import type { ReadinessInput } from '../areaReadiness'

function input(over: Partial<ReadinessInput> = {}): ReadinessInput {
  return { disposition: 'instruction', hasWords: false, hasStepper: false, stepperMoved: false, ...over }
}

describe('a Note only needs words', () => {
  it('is not ready with an empty note', () => {
    expect(commitReadiness(input({ disposition: 'note' }))).toEqual({ ready: false, help: NOTE_HELP })
  })

  it('is ready once there are words', () => {
    expect(commitReadiness(input({ disposition: 'note', hasWords: true }))).toEqual({ ready: true, help: null })
  })

  it('a moved stepper does NOT stand in for the note — a note is words, by definition', () => {
    const state = commitReadiness(input({ disposition: 'note', hasStepper: true, stepperMoved: true }))
    expect(state.ready).toBe(false)
  })
})

describe('an Instruction needs a stated change', () => {
  it('is not ready on a bare measurement, and says why', () => {
    expect(commitReadiness(input({ hasStepper: true }))).toEqual({ ready: false, help: STEP_HELP })
  })

  it('is ready once the stepper moves', () => {
    expect(commitReadiness(input({ hasStepper: true, stepperMoved: true }))).toEqual({ ready: true, help: null })
  })

  it('accepts words instead, when the measurement has no single number to step', () => {
    expect(commitReadiness(input({ hasWords: true }))).toEqual({ ready: true, help: null })
  })

  it('asks for words rather than a step when there is no stepper to move', () => {
    expect(commitReadiness(input())).toEqual({ ready: false, help: WORDS_HELP })
  })

  it('accepts words on a mark that also has an untouched stepper', () => {
    expect(commitReadiness(input({ hasStepper: true, hasWords: true })).ready).toBe(true)
  })
})

describe('the help line is present whenever the button is not', () => {
  const combinations: ReadinessInput[] = ['instruction', 'note'].flatMap((disposition) =>
    [false, true].flatMap((hasWords) =>
      [false, true].flatMap((hasStepper) =>
        [false, true].map((stepperMoved) => ({
          disposition: disposition as ReadinessInput['disposition'],
          hasWords,
          hasStepper,
          stepperMoved,
        })),
      ),
    ),
  )

  it('never leaves a disabled primary without an explanation', () => {
    for (const state of combinations) {
      const result = commitReadiness(state)
      expect(result.ready === (result.help === null)).toBe(true)
    }
  })
})
