import { describe, expect, it } from 'vitest'
import { fakeDocument } from '../fakeCssom'
import { readabilityOf } from '../readabilityReport'
import { snapshotSheets } from '../sheetSnapshot'
import { verdictFor } from '../captureVerdict'
import { geo, paint, shot } from '../pixelFixture'
import { witness } from '../pixelWitness'

const clean = shot()
const repainted = paint(clean, { x: 40, y: 60, w: 44, h: 5 }, [51, 51, 51])

/** No screenshot: the geometry-only readings the older verdicts were written against. */
const still = witness({ geometry: geo([0, 0, 10, 10]), pixels: null }, { geometry: geo([0, 0, 10, 10]), pixels: null })
const moved = witness({ geometry: geo([0, 0, 10, 10]), pixels: null }, { geometry: geo([0, 0, 10, 30]), pixels: null })
/** With a screenshot: the instrument that makes most of the old caveats untrue. */
const seenStill = witness({ geometry: geo([0, 0, 10, 10]), pixels: clean }, { geometry: geo([0, 0, 10, 10]), pixels: clean })
const seenMoved = witness({ geometry: geo([0, 0, 10, 10]), pixels: clean }, { geometry: geo([0, 0, 10, 10]), pixels: repainted })

const readable = readabilityOf(snapshotSheets(fakeDocument([{ href: 'a.css', rules: [{ selector: '.a' }] }])))
const partly = readabilityOf(
  snapshotSheets(fakeDocument([{ href: 'https://cdn/a.css', blocked: true }, { href: 'b.css', rules: [] }])),
)
const blind = readabilityOf(snapshotSheets(fakeDocument([{ href: 'https://b.stripecdn.com/a.css', blocked: true }])))

describe('what the panel says after a capture', () => {
  it('reports changes, and says out loud that a re-capture replaces', () => {
    const verdict = verdictFor({ change_count: 3, readability: readable, witness: still })
    expect(verdict.kind).toBe('changes')
    expect(verdict.headline).toBe('Captured 3 changes.')
    expect(verdict.body).toContain('it replaces, never stacks')
  })

  it('claims "nothing changed" ONLY when it could actually see', () => {
    const verdict = verdictFor({ change_count: 0, readability: readable, witness: still })
    expect(verdict.kind).toBe('nothing_changed')
    expect(verdict.body).toContain('this is a real answer, not a blind spot')
  })

  /**
   * §2's steer, and CAPTURE_SPEC §5.6 calls it load-bearing and forbids cutting it for length.
   * It lived in the DevTools card's idle body until 2026-08-26, when the card became the mode
   * row's fifth button and the body went with it. A rule created with DevTools' + button has no
   * "before" in the baseline, so it is in neither half of the diff — which reaches the designer
   * as a flatly wrong "Nothing changed." unless this sentence is attached to it.
   */
  it('tells a designer who added a NEW rule why we could not see it', () => {
    for (const readability of [readable, partly]) {
      const verdict = verdictFor({ change_count: 0, readability, witness: still })
      expect(verdict.kind).toBe('nothing_changed')
      expect(verdict.body).toContain("+ button")
      expect(verdict.body).toContain('edit an existing value instead')
    }
  })

  it('refuses to say "nothing changed" when it read no CSS at all', () => {
    // The stripe.com case: an empty diff over zero readable rules is not evidence.
    const verdict = verdictFor({ change_count: 0, readability: blind, witness: still })
    expect(verdict.kind).toBe('blind')
    expect(verdict.headline).toContain('could not read')
    expect(verdict.action).toBe('Capture a region')
  })

  it('warns about the route it cannot read when the page moved and the diff is empty', () => {
    const verdict = verdictFor({ change_count: 0, readability: readable, witness: moved })
    expect(verdict.kind).toBe('invisible_route')
    expect(verdict.body).toContain("+ button")
    // And carries its own false-positive caveat: this detector fires on animation too.
    expect(verdict.body).toContain('a carousel, an animation')
    expect(verdict.action).toBe('Capture a region')
  })

  it('prefers the blind verdict over the movement one — the bigger fact wins', () => {
    expect(verdictFor({ change_count: 0, readability: blind, witness: moved }).kind).toBe('blind')
  })

  it('qualifies a partial read even when it did find changes', () => {
    const verdict = verdictFor({ change_count: 1, readability: partly, witness: still })
    expect(verdict.kind).toBe('changes')
    expect(verdict.caveats).toContain('1 of 2 stylesheets could not be read')
  })

  it('carries what the detector is blind to, so a silent miss is on the record', () => {
    const verdict = verdictFor({ change_count: 1, readability: readable, witness: still })
    expect(verdict.caveats.join(' ')).toContain('blind to')
    expect(verdict.caveats.join(' ')).toContain('background-color')
    expect(verdict.caveats.join(' ')).toContain('no pixel diff for this capture')
  })
})

/**
 * A STALE CAVEAT IS WORSE THAN NO CAVEAT. Every capture used to ship "the change detector is
 * blind to: color, background-color, opacity, box-shadow…" — true of the geometry witness and
 * false the moment a screenshot diff exists. A list that is wrong on most captures is a list a
 * reviewer learns to skip, and then the entries that ARE still blind go unread too.
 */
describe('the caveats a capture carries', () => {
  it('no longer claims repaint blindness when the pixels were compared', () => {
    const verdict = verdictFor({ change_count: 1, readability: readable, witness: seenStill })
    const text = verdict.caveats.join(' ')
    expect(text).not.toContain('box-shadow')
    expect(text).not.toContain('background-color')
    expect(text).not.toContain('blind to')
  })

  it('still claims it when there was no screenshot to compare', () => {
    const verdict = verdictFor({ change_count: 1, readability: readable, witness: still })
    expect(verdict.caveats.join(' ')).toContain('box-shadow')
    expect(verdict.caveats.join(' ')).toContain('no pixel diff for this capture')
  })

  it('names what genuinely remains undetectable: identity, not existence', () => {
    const verdict = verdictFor({ change_count: 1, readability: readable, witness: seenStill })
    const text = verdict.caveats.join(' ')
    expect(text).toContain('+ button')
    expect(text).toContain('stylesheet we may not read')
  })

  it('says so plainly when neither instrument could run', () => {
    const none = witness({ geometry: geo([]), pixels: null }, { geometry: geo([]), pixels: null })
    const verdict = verdictFor({ change_count: 0, readability: readable, witness: none })
    expect(verdict.caveats).toContain('no change detector could run for this capture')
  })

  it('keeps the unreadable-sheet tally, which the pixel witness does not make untrue', () => {
    const verdict = verdictFor({ change_count: 0, readability: partly, witness: seenStill })
    expect(verdict.caveats.some((c) => c.includes('could not be read'))).toBe(true)
  })
})

describe('an empty diff with a pixel witness that saw something', () => {
  it('is an invisible route, reached through the screenshot rather than through geometry', () => {
    const verdict = verdictFor({ change_count: 0, readability: readable, witness: seenMoved })
    expect(verdict.kind).toBe('invisible_route')
    expect(verdict.body).toContain('looks different')
    expect(verdict.action).toBe('Capture a region')
  })

  it('is "nothing changed" when the screenshot agrees that nothing changed', () => {
    const verdict = verdictFor({ change_count: 0, readability: readable, witness: seenStill })
    expect(verdict.kind).toBe('nothing_changed')
  })
})
