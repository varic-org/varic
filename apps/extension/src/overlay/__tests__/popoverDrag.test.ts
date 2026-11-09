import { describe, expect, it } from 'vitest'
import { DRAG_THRESHOLD_PX, KEY_STEP_PX, clampPopover, isDrag, keyMove } from '../popoverDrag'

/**
 * A popover can be dragged out of the way by the drag handle in its header. Two things must
 * hold wherever it is dropped: it never leaves the window, and a click on the handle is not
 * a drag.
 */
const VIEWPORT = { w: 1000, h: 700 }
const SIZE = { w: 286, h: 300 }

describe('where a dragged popover may sit', () => {
  it('is left where it was put when that is inside the window', () => {
    expect(clampPopover({ left: 200, top: 150 }, SIZE, VIEWPORT)).toEqual({ left: 200, top: 150 })
  })

  it('stops 8px short of each edge', () => {
    expect(clampPopover({ left: -400, top: 150 }, SIZE, VIEWPORT).left).toBe(8)
    expect(clampPopover({ left: 5000, top: 150 }, SIZE, VIEWPORT).left).toBe(1000 - 286 - 8)
    expect(clampPopover({ left: 200, top: -400 }, SIZE, VIEWPORT).top).toBe(8)
    expect(clampPopover({ left: 200, top: 5000 }, SIZE, VIEWPORT).top).toBe(700 - 300 - 8)
  })

  it('stops at each corner on both axes at once', () => {
    const right = 1000 - 286 - 8
    const bottom = 700 - 300 - 8
    expect(clampPopover({ left: -9, top: -9 }, SIZE, VIEWPORT)).toEqual({ left: 8, top: 8 })
    expect(clampPopover({ left: 9999, top: -9 }, SIZE, VIEWPORT)).toEqual({ left: right, top: 8 })
    expect(clampPopover({ left: -9, top: 9999 }, SIZE, VIEWPORT)).toEqual({ left: 8, top: bottom })
    expect(clampPopover({ left: 9999, top: 9999 }, SIZE, VIEWPORT)).toEqual({ left: right, top: bottom })
  })

  it('pins a popover taller or wider than the window to the top-left inset, header in reach', () => {
    expect(clampPopover({ left: 300, top: 300 }, { w: 1200, h: 900 }, VIEWPORT)).toEqual({ left: 8, top: 8 })
  })
})

describe('a press on the handle', () => {
  const from = { x: 100, y: 100 }

  it('is a click under 4px of travel, and a drag from 4px', () => {
    expect(DRAG_THRESHOLD_PX).toBe(4)
    expect(isDrag(from, from)).toBe(false)
    expect(isDrag(from, { x: 103, y: 100 })).toBe(false)
    expect(isDrag(from, { x: 104, y: 100 })).toBe(true)
    expect(isDrag(from, { x: 100, y: 96 })).toBe(true)
  })
})

describe('moving it from the keyboard', () => {
  const at = { left: 100, top: 100 }

  it('steps 16px per arrow key', () => {
    expect(KEY_STEP_PX).toBe(16)
    expect(keyMove('ArrowLeft', at)).toEqual({ left: 84, top: 100 })
    expect(keyMove('ArrowRight', at)).toEqual({ left: 116, top: 100 })
    expect(keyMove('ArrowUp', at)).toEqual({ left: 100, top: 84 })
    expect(keyMove('ArrowDown', at)).toEqual({ left: 100, top: 116 })
  })

  it('moves on nothing else — Tab, Enter and letters are not the grip`s', () => {
    for (const other of ['Tab', 'Enter', 'a', 'Home', 'Escape']) expect(keyMove(other, at)).toBeNull()
  })
})
