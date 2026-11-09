import { describe, expect, it } from 'vitest'
import { HELD_NONE, isEditable, isLensKey, reduceHeld } from '../heldKeys'
import type { Held, HeldEvent } from '../heldKeys'

/**
 * Two keys are HELD in Pick: Shift (measure) and Z (the lens). A held key is state, and state
 * read off key events goes wrong in the same three ways every time — a key released while
 * the window was not looking, a letter that was meant for a text field, and auto-repeat.
 */
type KeyOver = Partial<Extract<HeldEvent, { type: 'keydown' | 'keyup' }>>
const key = (type: 'keydown' | 'keyup', name: string, over: KeyOver = {}): HeldEvent => ({
  type,
  key: name,
  repeat: false,
  modified: false,
  editable: false,
  ...over,
})
const run = (events: HeldEvent[], from: Held = HELD_NONE): Held =>
  events.reduce((held, event) => reduceHeld(held, event).held, from)

describe('Shift', () => {
  it('is held from keydown to keyup', () => {
    expect(run([key('keydown', 'Shift')])).toEqual({ shift: true, lens: false })
    expect(run([key('keydown', 'Shift'), key('keyup', 'Shift')])).toEqual(HELD_NONE)
  })

  it('is never kept from the page — it is a modifier and triggers nothing alone', () => {
    expect(reduceHeld(HELD_NONE, key('keydown', 'Shift')).consume).toBe(false)
    expect(reduceHeld({ shift: true, lens: false }, key('keyup', 'Shift')).consume).toBe(false)
  })

  it('is cleared when the window loses focus — the keyup of a Cmd-Tab never arrives', () => {
    expect(run([key('keydown', 'Shift'), key('keydown', 'z'), { type: 'blur' }])).toEqual(HELD_NONE)
  })

  it('a stuck Shift heals on the next pointer event, which carries the truth', () => {
    const stuck = run([key('keydown', 'Shift')])
    expect(reduceHeld(stuck, { type: 'pointer', shiftKey: false }).held.shift).toBe(false)
    expect(reduceHeld(HELD_NONE, { type: 'pointer', shiftKey: true }).held.shift).toBe(true)
  })

  it('a pointer event that agrees changes nothing at all', () => {
    const held = { shift: true, lens: true }
    expect(reduceHeld(held, { type: 'pointer', shiftKey: true }).held).toBe(held)
  })
})

describe('Z, the lens key', () => {
  it('raises the lens on keydown and drops it on keyup, and the page sees neither', () => {
    const down = reduceHeld(HELD_NONE, key('keydown', 'z'))
    expect(down).toEqual({ held: { shift: false, lens: true }, consume: true })
    expect(reduceHeld(down.held, key('keyup', 'z'))).toEqual({ held: HELD_NONE, consume: true })
  })

  it('works with Shift held, when the key arrives as a capital', () => {
    expect(run([key('keydown', 'Shift'), key('keydown', 'Z')])).toEqual({ shift: true, lens: true })
  })

  it('ignores key repeat — one shot per physical press — while still keeping it from the page', () => {
    const held = { shift: false, lens: false }
    expect(reduceHeld(held, key('keydown', 'z', { repeat: true }))).toEqual({ held, consume: true })
  })

  it('is left alone in a text field: the letter is typed, no lens', () => {
    expect(reduceHeld(HELD_NONE, key('keydown', 'z', { editable: true }))).toEqual({ held: HELD_NONE, consume: false })
    expect(reduceHeld(HELD_NONE, key('keyup', 'z', { editable: true }))).toEqual({ held: HELD_NONE, consume: false })
  })

  it('is left alone with Cmd, Ctrl or Alt — Cmd+Z is still the page`s undo', () => {
    expect(reduceHeld(HELD_NONE, key('keydown', 'z', { modified: true }))).toEqual({ held: HELD_NONE, consume: false })
    expect(isLensKey({ key: 'z', modified: true }, false)).toBe(false)
    expect(isLensKey({ key: 'Z', modified: false }, false)).toBe(true)
    expect(isLensKey({ key: 'z', modified: false }, true)).toBe(false)
    expect(isLensKey({ key: 'x', modified: false }, false)).toBe(false)
  })

  it('ends when Cmd or Ctrl arrives mid-hold, because macOS then never sends the Z keyup', () => {
    for (const mod of ['Meta', 'Control']) {
      expect(run([key('keydown', 'z'), key('keydown', mod, { modified: true })]).lens).toBe(false)
    }
  })

  /**
   * Holding Z through a click on a text element moves focus into the popover's field. Each
   * auto-repeat was then judged afresh as typing: zzzz in the field, previewed onto the
   * customer's page.
   */
  it('focus moved into a field mid-hold: the repeats and the keyup stay ours, nothing is typed', () => {
    let held = run([key('keydown', 'z')])
    for (let i = 0; i < 5; i++) {
      const step = reduceHeld(held, key('keydown', 'z', { repeat: true, editable: true }))
      expect(step.consume).toBe(true)
      held = step.held
    }
    expect(held.lens).toBe(true)
    expect(reduceHeld(held, key('keyup', 'z', { editable: true }))).toEqual({ held: HELD_NONE, consume: true })
  })

  it('a press that BEGAN in a field is typing for its whole length', () => {
    const step = reduceHeld(HELD_NONE, key('keydown', 'z', { repeat: true, editable: true }))
    expect(step).toEqual({ held: HELD_NONE, consume: false })
  })

  it('no other key touches it', () => {
    const up = run([key('keydown', 'z')])
    expect(reduceHeld(up, key('keydown', 'a'))).toEqual({ held: up, consume: false })
    expect(reduceHeld(up, key('keydown', 'Escape'))).toEqual({ held: up, consume: false })
  })
})

describe('which focus counts as typing', () => {
  it('a textarea, a text input and anything contenteditable', () => {
    expect(isEditable({ tagName: 'TEXTAREA' })).toBe(true)
    expect(isEditable({ tagName: 'INPUT', type: 'text' })).toBe(true)
    expect(isEditable({ tagName: 'INPUT' })).toBe(true)
    expect(isEditable({ tagName: 'INPUT', type: 'search' })).toBe(true)
    expect(isEditable({ tagName: 'DIV', isContentEditable: true })).toBe(true)
  })

  it('not a button, a checkbox, a stepper or nothing at all', () => {
    expect(isEditable({ tagName: 'BUTTON' })).toBe(false)
    expect(isEditable({ tagName: 'INPUT', type: 'checkbox' })).toBe(false)
    expect(isEditable({ tagName: 'DIV', isContentEditable: false })).toBe(false)
    expect(isEditable(null)).toBe(false)
  })
})
