import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  DIRTY_TOAST,
  HINT_ANCHORED,
  HINT_IDLE,
  anchorAnnouncement,
  candidateAnnouncement,
  clickIntent,
  clickOnNothing,
  escTarget,
  hintFor,
  hoverKind,
  isShiftClick,
  lensAllowed,
} from '../pickRules'
import { addMeasureEntry } from '../../capture/areaEntry'
import { gapMark } from '../../capture/measureMarks'
import { snappedGap } from '../../capture/measureGeometry'
import { testCapture, testDraft } from '../../capture/draftFixture'
import type { Box } from '../../capture/elementWalk'
import type { ClickIntent, PickState } from '../pickRules'

/**
 * SHIFT DECIDES. One picker mode does two jobs — change one element, measure between two —
 * and the only thing telling them apart is whether Shift was down on the click. This file is
 * that rule as a designer meets it, one state at a time.
 */
const plain = { shift: false, sameElement: false, dirty: false }
const shifted = { shift: true, sameElement: false, dirty: false }
const STATES: PickState[] = ['idle', 'anchored', 'picked', 'measured']

function box(left: number, top: number, right: number, bottom: number): Box {
  return { left, top, right, bottom, width: right - left, height: bottom - top }
}

describe('a plain click', () => {
  it.each(STATES)('picks the element under it from %s', (state) => {
    expect(clickIntent(state, plain)).toBe('pick')
  })

  it('picks even the element already chosen, and even over unsaved steps — as a re-pick always did', () => {
    for (const state of STATES) {
      expect(clickIntent(state, { shift: false, sameElement: true, dirty: true })).toBe('pick')
    }
  })
})

describe('a Shift-click', () => {
  const rows: Array<[PickState, string, { sameElement: boolean; dirty: boolean }, ClickIntent]> = [
    ['idle', 'sets the first element', { sameElement: false, dirty: false }, 'anchor'],
    ['anchored', 'on another element completes the measurement', { sameElement: false, dirty: false }, 'measure'],
    ['anchored', 'on the first element again does nothing', { sameElement: true, dirty: false }, 'ignore'],
    ['picked', 'on another element measures from the picked one', { sameElement: false, dirty: false }, 'measure'],
    ['picked', 'on the picked element does nothing', { sameElement: true, dirty: false }, 'ignore'],
    ['picked', 'over unsaved steps is refused, and nothing is discarded', { sameElement: false, dirty: true }, 'refuse-dirty'],
    ['picked', 'on the picked element is ignored before it is refused', { sameElement: true, dirty: true }, 'ignore'],
    ['measured', 'on another element re-measures from the same first one', { sameElement: false, dirty: false }, 'measure'],
    ['measured', 'on either measured element does nothing', { sameElement: true, dirty: false }, 'ignore'],
  ]
  it.each(rows)('from %s, %s', (state, _what, facts, expected) => {
    expect(clickIntent(state, { shift: true, ...facts })).toBe(expected)
  })

  it('never picks, in any state', () => {
    for (const state of STATES) expect(clickIntent(state, shifted)).not.toBe('pick')
  })

  it('says why it was refused, in words that name the way out', () => {
    expect(DIRTY_TOAST).toBe('Add or cancel this change first — measuring starts from the page as it is.')
  })
})

describe('Esc, one rung per press', () => {
  it('closes an open popover and stays armed', () => {
    expect(escTarget('picked')).toBe('close')
    expect(escTarget('measured')).toBe('close')
  })

  it('drops a lone anchor and stays armed — no popover, so focus is left where it is', () => {
    expect(escTarget('anchored')).toBe('drop')
  })

  it('with nothing chosen it disarms', () => {
    expect(escTarget('idle')).toBe('disarm')
  })

  it('walks every state down to disarmed in exactly two presses', () => {
    for (const start of ['anchored', 'picked', 'measured'] as PickState[]) {
      expect(escTarget(start)).not.toBe('disarm')
      // Whatever the first press let go of, the mode is then idle.
      expect(escTarget('idle')).toBe('disarm')
    }
  })
})

/**
 * A designer lets go of Shift a few milliseconds before the mouse button. Read at the click
 * alone, that was a PLAIN click: it picked the second element and silently threw the first
 * pick away.
 */
describe('was Shift down for this click', () => {
  it('counts when it was down at the press, even if released before the button', () => {
    expect(isShiftClick(true, false)).toBe(true)
  })

  it('counts when it went down mid-press, and when it was down throughout', () => {
    expect(isShiftClick(false, true)).toBe(true)
    expect(isShiftClick(true, true)).toBe(true)
  })

  it('does not count when it was never down', () => {
    expect(isShiftClick(false, false)).toBe(false)
  })
})

describe('a click on nothing pickable', () => {
  it('plain: lets go of whatever is open, as it always did', () => {
    for (const state of ['anchored', 'picked', 'measured'] as PickState[]) expect(clickOnNothing(state, false)).toBe('idle')
  })

  it('does nothing when nothing is open, or when Shift was down', () => {
    expect(clickOnNothing('idle', false)).toBe('ignore')
    for (const state of STATES) expect(clickOnNothing(state, true)).toBe('ignore')
  })
})

describe('what a pointer move draws', () => {
  it('idle: the hover box and chip, Shift or not', () => {
    expect(hoverKind('idle', false)).toBe('pick')
    expect(hoverKind('idle', true)).toBe('pick')
  })

  it('anchored: the plain hover, and the live gap while Shift is held', () => {
    expect(hoverKind('anchored', false)).toBe('pick')
    expect(hoverKind('anchored', true)).toBe('measure')
  })

  it('picked: nothing under an open popover', () => {
    expect(hoverKind('picked', false)).toBe('none')
  })

  it('picked, Shift held: the live gap from the picked element — what a Shift-click would measure', () => {
    expect(hoverKind('picked', true)).toBe('measure')
  })

  it('measured: nothing, whatever is held', () => {
    expect(hoverKind('measured', true)).toBe('none')
    expect(hoverKind('measured', false)).toBe('none')
  })
})

describe('the hint pill', () => {
  it('says the exact words for each state', () => {
    expect(hintFor('idle')).toBe('Click to change an element · Shift-click two to measure between them')
    expect(hintFor('anchored')).toBe('Shift-click the second element · Esc to drop the first')
    expect([HINT_IDLE, HINT_ANCHORED]).toHaveLength(2)
  })

  it('is absent while a popover is the thing to read', () => {
    expect(hintFor('picked')).toBeNull()
    expect(hintFor('measured')).toBeNull()
  })
})

describe('where the lens may show', () => {
  it('is wherever the page is being read: no popover up', () => {
    expect(lensAllowed('idle')).toBe(true)
    expect(lensAllowed('anchored')).toBe(true)
    expect(lensAllowed('picked')).toBe(false)
    expect(lensAllowed('measured')).toBe(false)
  })
})

/**
 * PEEK IS GONE (2026-10-13). Holding Shift and moving the pointer used to step the pick
 * popover aside. It hid a field mid-word and sent the next keystroke to the customer's page;
 * the drag handle is how a popover gets out of the way now. Nothing may bring it back by
 * accident: no state, no style, no copy.
 */
describe('nothing steps the popover aside any more', () => {
  const HERE = dirname(dirname(fileURLToPath(import.meta.url)))
  const files = ['pickMode.ts', 'pickRules.ts', 'pickMeasure.ts', 'pickPopover.ts', 'captureController.ts', 'overlayStyles.ts', 'measureLayer.ts']

  it.each(files)('%s holds no peek state, style or copy', (file) => {
    const code = readFileSync(join(HERE, file), 'utf8')
      .split('\n')
      .filter((line) => !/^\s*(\*|\/\/|\/\*)/.test(line))
      .join('\n')
    expect(code).not.toMatch(/peek/i)
    expect(code).not.toContain('Panel hidden while Shift is held')
  })

  it('the mode never hides the popover layer', () => {
    expect(readFileSync(join(HERE, 'pickMode.ts'), 'utf8')).not.toContain('style.visibility')
  })

  it('every Esc rung is one a designer can reach: close a popover, drop an anchor, disarm', () => {
    expect(STATES.map((state) => escTarget(state))).toEqual(['disarm', 'drop', 'close', 'close'])
  })
})

describe('what a screen reader hears while measuring', () => {
  const anchor = box(0, 0, 100, 40)

  it('names the first element and the next step', () => {
    expect(anchorAnnouncement('button.cta')).toBe('Measuring from button.cta. Shift-click the second element.')
  })

  it('reads the distance, the containment or the overlap', () => {
    const size = { w: 120.4, h: 40 }
    expect(candidateAnnouncement('a.link', size, snappedGap(anchor, box(0, 64, 100, 100)), 'button.cta')).toBe(
      'a.link, 120 by 40 pixels, 24px from button.cta',
    )
    expect(candidateAnnouncement('span', size, snappedGap(anchor, box(10, 10, 50, 30)), 'button.cta')).toBe(
      'span, 120 by 40 pixels, inside button.cta',
    )
    expect(candidateAnnouncement('div', size, snappedGap(anchor, box(50, 20, 150, 80)), 'button.cta')).toBe(
      'div, 120 by 40 pixels, overlaps',
    )
  })
})

/**
 * THE WIRE DID NOT CHANGE. A measurement made by two Shift-clicks is committed through the
 * same two functions the Measure mode used — `gapMark`, then `addMeasureEntry` — so what the
 * backend receives is what it always received.
 */
describe('a Shift-click measurement on the wire', () => {
  it('is a measure entry with two targets and the same intent shape', () => {
    const { mark } = gapMark(box(0, 0, 100, 40), box(0, 64, 100, 100), { a: 'button.cta', b: 'a.link' })
    if (mark === null) throw new Error('expected a gap')
    const entry = addMeasureEntry(testDraft(), {
      marks: [mark],
      targets: [testCapture('button.cta'), testCapture('a.link')],
      disposition: 'instruction',
      change: { kind: 'style', property: 'distance', from: '24px', to: '32px', delta: 8 },
      note: '',
      env: { dpr: 2, zoom: 1, scroll: { x: 0, y: 0 } },
      caps: { targets_failed_count: 0 },
    })
    expect(entry.mode).toBe('measure')
    expect(entry.intent.kind).toBe('measure')
    expect(entry.targets).toHaveLength(2)
    expect(entry.intent.marks).toEqual([mark])
    expect(mark).toMatchObject({ kind: 'gap', from: 'button.cta', to: 'a.link', distance: 24, label: '24px' })
    expect(entry.intent.should_be).toMatchObject({ property: 'distance', to: '32px' })
  })
})
