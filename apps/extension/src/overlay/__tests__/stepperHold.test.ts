import { describe, expect, it } from 'vitest'
import { HOLD } from '../../capture/stepper'
import { repeatGap } from '../stepperHold'

describe('repeatGap', () => {
  it('matches the spec: 400ms delay, then 60ms, then 30ms after a further second', () => {
    expect(HOLD).toEqual({ delayMs: 400, intervalMs: 60, accelerateAfterMs: 1000, fastIntervalMs: 30 })
  })

  it('waits the full delay before the first repeat', () => {
    expect(repeatGap(0)).toBe(400)
    expect(repeatGap(399)).toBe(400)
  })

  it('repeats at 60ms once the hold has passed the delay', () => {
    expect(repeatGap(400)).toBe(60)
    expect(repeatGap(1399)).toBe(60)
  })

  it('accelerates a second after the repeats started, not a second after pointerdown', () => {
    expect(repeatGap(1400)).toBe(30)
    expect(repeatGap(5000)).toBe(30)
  })
})
