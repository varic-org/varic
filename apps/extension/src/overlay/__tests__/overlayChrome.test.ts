import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { CSS_TEXT } from '../overlayStyles'
import { GRIP_LABEL } from '../popoverDrag'
import { SHOT_ATTRIBUTE } from '../../capture/pixelService'
import { WASHES } from '../../ui/tokens'

/**
 * THE OVERLAY'S OWN CHROME MUST NOT EAT THE PAGE'S CLICKS.
 *
 * Everything the overlay paints on a customer's page sits above it, so anything that takes
 * pointer events and holds no control is a dead zone the designer cannot see the edges of.
 * The toast is the case that bit: `class="toast surface"`, and `.surface` carries
 * `pointer-events: auto` for panels that DO hold controls.
 */
function block(selector: string): string {
  const at = CSS_TEXT.indexOf(`${selector} {`)
  expect(at, `${selector} is not in CSS_TEXT`).toBeGreaterThan(-1)
  return CSS_TEXT.slice(at, CSS_TEXT.indexOf('}', at))
}

describe('the toast', () => {
  it('does not take pointer events', () => {
    expect(block('.toast')).toContain('pointer-events: none')
  })

  /**
   * SOURCE ORDER IS THE WHOLE FIX. `.toast` and `.surface` are both single-class selectors,
   * so they have identical specificity and the last one declared wins. If the sheet is ever
   * reassembled with SURFACE after CONTROLS, `pointer-events: auto` comes back and the dock
   * is unclickable again for TOAST_MS — with every test still green unless this one exists.
   */
  it('is declared after .surface, which is what makes the override win', () => {
    expect(CSS_TEXT.indexOf('.toast {')).toBeGreaterThan(CSS_TEXT.indexOf('.surface {'))
  })

  /**
   * AND IT CLEARS THE BOTTOM CHROME OUTRIGHT.
   *
   * pointer-events: none alone was not enough: the toast still covered the dock opaquely, so
   * a click aimed at the VISIBLE toast fell through and silently pressed whichever dock
   * control was hidden underneath. A designer cannot aim at a control they cannot see, so
   * "harmless to click" is not the same as "not in the way".
   *
   * The dock is bottom: 20px and 44px tall, so it occupies 20-64px.
   * Anything under 64px overlaps it again.
   */
  it('sits clear of the dock, not merely click-through', () => {
    const bottom = /bottom:\s*(\d+)px/.exec(block('.toast'))
    expect(bottom, '.toast must declare a px bottom').not.toBeNull()
    expect(Number(bottom![1])).toBeGreaterThanOrEqual(64)
  })
})

/**
 * THE POINTER IS NEVER HIDDEN. The always-on loupe hid the system cursor behind its own
 * crosshair for the whole of Measure mode. The lens that replaced it is beside the pointer
 * and only while Z is held, so nothing in the sheet may take the cursor away.
 */
describe('the cursor', () => {
  it('is never hidden by anything the overlay paints', () => {
    expect(CSS_TEXT).not.toMatch(/cursor:\s*none/)
    expect(block('.hit')).toContain('cursor: crosshair')
  })

  it('took the old crosshair and its stale state with it', () => {
    for (const gone of ['hit--aim', '.aim', 'loupe--stale', '.grid', 'mbox--hover']) {
      expect(CSS_TEXT, gone).not.toContain(gone)
    }
  })
})

/**
 * A SCREENSHOT MUST NOT CONTAIN OUR OWN CHROME, AND A CLICK DURING ONE MUST NOT REACH THE
 * PAGE. The host used to be "hidden" with an inline display:none, which the sheet's own
 * `:host { display: block !important }` silently overrode — every pick crop carried our
 * hover box and dock. The curtain is a rule in the sheet, keyed on an attribute.
 */
describe('the screenshot curtain', () => {
  const rule = `:host([${SHOT_ATTRIBUTE}]) .layer:not([data-layer="hit"]) { opacity: 0; }`

  it('takes every layer but the hit layer to nothing while a shot is taken', () => {
    expect(CSS_TEXT).toContain(rule)
  })

  it('is keyed on the attribute the pixel service actually sets', () => {
    const capture = join(dirname(dirname(dirname(fileURLToPath(import.meta.url)))), 'capture')
    const shot = readFileSync(join(capture, 'overlayShot.ts'), 'utf8')
    expect(SHOT_ATTRIBUTE).toBe('data-shot')
    expect(shot).toContain('host?.setAttribute(SHOT_ATTRIBUTE')
    expect(shot).toContain('host?.removeAttribute(SHOT_ATTRIBUTE)')
    // ONE mechanism: the inline display write that did nothing is gone from every path.
    const service = readFileSync(join(capture, 'pixelService.ts'), 'utf8')
    expect(service + shot).not.toMatch(/style\.(setProperty|removeProperty)\('display'/)
    expect(service.match(/createOverlayShot\(/g)).toHaveLength(1)
  })

  it('does not use visibility — a hidden popover cannot take the focus it is given mid-shot', () => {
    expect(CSS_TEXT).not.toMatch(/:host\(\[data-shot\]\)[^{]*\{[^}]*visibility/)
  })

  it('has no transition on a layer to fade our chrome back into the picture', () => {
    expect(block('.layer')).not.toContain('transition')
  })
})

/** Every popover moves by a drag handle in its header (popoverDrag.ts), and stays where put. */
describe('a draggable popover', () => {
  const shellSource = readFileSync(join(dirname(dirname(fileURLToPath(import.meta.url))), 'popoverShell.ts'), 'utf8')
  const dragSource = readFileSync(join(dirname(dirname(fileURLToPath(import.meta.url))), 'popoverDrag.ts'), 'utf8')

  it('has a dedicated handle: bordered, a grab cursor, no touch scrolling', () => {
    const grip = block('.pop__grip')
    expect(grip).toContain('border: 1px solid var(--vp-line-strong)')
    expect(grip).toContain('cursor: grab')
    expect(grip).toContain('touch-action: none')
    expect(CSS_TEXT).toContain('.pop--dragging .pop__grip { cursor: grabbing; }')
  })

  it('the rest of the header is ordinary text: no grab cursor, selectable, scrolls on touch', () => {
    const head = block('.pop__head')
    for (const taken of ['cursor', 'user-select', 'touch-action']) expect(head, taken).not.toContain(taken)
  })

  it('a drag starts only from the handle — nothing listens for a press on the header', () => {
    expect(dragSource).toContain("grip.addEventListener('pointerdown'")
    expect(dragSource).toContain('grip.setPointerCapture(event.pointerId)')
    expect(dragSource).not.toMatch(/head\.addEventListener|head\.setPointerCapture/)
    expect(shellSource).not.toMatch(/head\.addEventListener/)
  })

  it('the handle says what it does, to a pointer and to a screen reader', () => {
    expect(GRIP_LABEL).toBe('Move this panel. Arrow keys move it, Home puts it back.')
    expect(shellSource).toContain("grip.setAttribute('aria-label', GRIP_LABEL)")
    expect(shellSource).toContain("grip.title = 'Drag to move'")
  })

  it('never replays its entrance on drop', () => {
    expect(CSS_TEXT).toContain('.pop--settled { animation: none; }')
  })

  it('has no transition on the popover — one that lags the pointer reads as broken', () => {
    expect(block('.pop')).not.toContain('transition')
  })

  it('nothing in the sheet steps a popover or its dimming aside (peek was cut)', () => {
    expect(CSS_TEXT).not.toMatch(/peek/i)
  })

  it('the handle is a real control, skipped when a popover opens so focus lands where it did', () => {
    expect(shellSource).toContain("el('button', 'pop__grip'")
    expect(shellSource).toContain('button:not(.pop__grip)')
  })
})

/** The measurement is drawn on a layer of its own, above the selection and under the lens. */
describe('the layers', () => {
  it('stack hit < highlight < select < measure < lens < chrome < popover < toast', () => {
    const z = (name: string): number => Number(new RegExp(`\\[data-layer="${name}"\\] \\{ z-index: (\\d+)`).exec(CSS_TEXT)?.[1])
    const order = ['hit', 'highlight', 'select', 'measure', 'loupe', 'chrome', 'popover', 'toast'].map(z)
    expect(order.every((n) => Number.isFinite(n))).toBe(true)
    expect([...order].sort((a, b) => a - b)).toEqual(order)
    expect(CSS_TEXT).not.toContain('[data-layer="grid"]')
  })
})

/**
 * COLOURS COME FROM THE TOKEN RECORD, NOT FROM MEMORY.
 *
 * `ui/tokens.ts` exists so one palette change cannot leave three files disagreeing, and this
 * file already imported it — while still spelling five colours as hand-written literals,
 * including two casts of the same warm near-black `scrim` is built from. That is the exact
 * hand-copy drift the module was created to stop, and it is invisible until someone changes
 * the palette and two of the three places move.
 */
describe('the overlay stylesheet', () => {
  const source = readFileSync(join(dirname(dirname(fileURLToPath(import.meta.url))), 'overlayStyles.ts'), 'utf8')

  it('spells no colour of its own', () => {
    // Comments are allowed to quote the literals they replaced — that history is the reason
    // the tokens exist — so only real declarations are checked.
    const code = source
      .split('\n')
      .filter((line) => !line.trimStart().startsWith('*') && !line.trimStart().startsWith('/*'))
      .join('\n')
    expect(code).not.toMatch(/rgba\(\s*\d/)
    // #FFF is the one literal left, and deliberately: it is text on a solid accent-ink
    // button, not a palette value, so there is nothing for it to drift out of step with.
    for (const [, hex] of code.matchAll(/:\s*(#[0-9a-fA-F]{3,8})\b/g)) {
      expect(hex.toUpperCase()).toBe('#FFF')
    }
  })

  it('takes them from the shared record instead', () => {
    expect(source).toContain("from '../ui/tokens'")
    for (const token of ['liftContact', 'liftLong', 'liftLoupe', 'focusHalo']) {
      expect(WASHES).toHaveProperty(token)
    }
  })
})
