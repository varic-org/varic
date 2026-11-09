/**
 * Which of the two held keys are down: Shift (measure) and Z (the lens). Pure, so the rules
 * that are easy to get wrong — a Shift left "down" by Cmd-Tab, a Z typed into a text field,
 * key repeat — are pinned by a Node test instead of discovered on a customer's page.
 */

export interface Held {
  shift: boolean
  lens: boolean
}

export const HELD_NONE: Held = { shift: false, lens: false }
export const LENS_KEY = 'z'

export type HeldEvent =
  | {
      type: 'keydown' | 'keyup'
      key: string
      repeat: boolean
      /** Cmd, Ctrl or Alt is down: `Cmd+Z` is the page's undo, never ours. */
      modified: boolean
      /** Focus is in a text field, ours or the page's. */
      editable: boolean
    }
  | { type: 'blur' }
  | { type: 'pointer'; shiftKey: boolean }

export interface FocusLike {
  tagName?: string
  type?: string
  isContentEditable?: boolean
}

const NOT_TEXT = ['button', 'checkbox', 'radio', 'range', 'color', 'file', 'image', 'reset', 'submit']

/** Would a letter typed now land in this element? */
export function isEditable(node: FocusLike | null | undefined): boolean {
  if (node == null || node.tagName === undefined) return false
  const tag = node.tagName.toLowerCase()
  if (tag === 'textarea' || tag === 'select') return true
  if (tag === 'input') return !NOT_TEXT.includes((node.type ?? 'text').toLowerCase())
  return node.isContentEditable === true
}

export function isLensKey(event: { key: string; modified: boolean }, editable: boolean): boolean {
  return event.key.toLowerCase() === LENS_KEY && !event.modified && !editable
}

/**
 * `consume` is true only for the lens key: the page must never see a bare `z` while armed.
 * Shift is a modifier, triggers nothing alone, and is never consumed.
 */
export function reduceHeld(held: Held, event: HeldEvent): { held: Held; consume: boolean } {
  if (event.type === 'blur') return { held: HELD_NONE, consume: false }
  if (event.type === 'pointer') {
    // Every pointer event carries the truth about Shift, so a stuck flag heals on the next move.
    return { held: held.shift === event.shiftKey ? held : { ...held, shift: event.shiftKey }, consume: false }
  }
  const down = event.type === 'keydown'
  if (event.key === 'Shift') return { held: held.shift === down ? held : { ...held, shift: down }, consume: false }
  if (event.key.toLowerCase() !== LENS_KEY) {
    // macOS never delivers the Z keyup while Cmd is down, so Cmd arriving ends the hold.
    const ends = down && held.lens && (event.key === 'Meta' || event.key === 'Control')
    return { held: ends ? { ...held, lens: false } : held, consume: false }
  }
  if (!down) {
    if (held.lens) return { held: { ...held, lens: false }, consume: true }
    return { held, consume: isLensKey(event, event.editable) }
  }
  // A PRESS THAT BEGAN AS A LENS PRESS STAYS OURS UNTIL ITS KEYUP, wherever focus went since.
  // Holding Z through a click moves focus into the popover's text field; were the repeats then
  // judged afresh as "typing", they would be typed — zzzz, previewed onto the customer's page.
  if (held.lens) return { held, consume: true }
  if (!isLensKey(event, event.editable)) return { held, consume: false }
  if (event.repeat) return { held, consume: true }
  return { held: { ...held, lens: true }, consume: true }
}
