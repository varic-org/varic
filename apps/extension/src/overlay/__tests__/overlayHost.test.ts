import { describe, expect, it } from 'vitest'
import { anyPainted } from '../overlayHost'

/**
 * "Is anything of ours on screen?" — asked before every screenshot. When the answer is no,
 * the overlay is not curtained at all, which is what keeps a DevTools auto-capture from
 * blinking the page a second after every edit.
 */
const empty = { children: [] }
const bare = { hit: empty, highlight: empty, select: empty, measure: empty, loupe: empty, chrome: empty, popover: empty, toast: empty }

describe('whether the overlay has anything painted', () => {
  it('no: every layer empty', () => {
    expect(anyPainted(bare)).toBe(false)
  })

  it('no: only the dock, hidden because nothing is armed — the state of a recording', () => {
    expect(anyPainted({ ...bare, chrome: { children: [{ hidden: true }] } })).toBe(false)
  })

  it('no: only the hit layer, which is a transparent sheet', () => {
    expect(anyPainted({ ...bare, hit: { children: [{ hidden: false }] } })).toBe(false)
  })

  it('yes: a toast', () => {
    expect(anyPainted({ ...bare, toast: { children: [{}] } })).toBe(true)
  })

  it('yes: the dock of an armed mode, a hover box, a selection, a popover', () => {
    for (const layer of ['chrome', 'highlight', 'select', 'measure', 'loupe', 'popover']) {
      expect(anyPainted({ ...bare, [layer]: { children: [{ hidden: false }] } }), layer).toBe(true)
    }
  })

  it('yes: the hint pill beside a hidden dock', () => {
    expect(anyPainted({ ...bare, chrome: { children: [{ hidden: true }, { hidden: false }] } })).toBe(true)
  })
})
