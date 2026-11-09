import { describe, expect, it } from 'vitest'
import { LIST_CSS } from '../panelListStyles'
import { PALETTE } from '../../ui/tokens'
import { contrast } from '../../ui/__tests__/tokens.test'

/**
 * SHAPES THAT CARRY MEANING NEED A COLOUR THAT CAN BE SEEN.
 *
 * `--panel-line` is a divider colour: 1.28:1 on `--panel`, which is right for separating two
 * filled areas and wrong for anything that IS the figure. The empty state's badge is a dashed
 * border with no fill and no icon behind it, so drawn in a hairline colour the whole element
 * disappears and the empty state reads as a rendering failure.
 */
function ruleFor(selector: string): string {
  const at = LIST_CSS.indexOf(`${selector} {`)
  expect(at, `${selector} is not in LIST_CSS`).toBeGreaterThan(-1)
  return LIST_CSS.slice(at, LIST_CSS.indexOf('}', at))
}

describe('the empty state badge', () => {
  it('is drawn in a colour that survives on the panel ground', () => {
    expect(ruleFor('.empty .big')).toContain('var(--panel-4)')
    expect(contrast(PALETTE.panel4, PALETTE.panel)).toBeGreaterThan(3)
  })

  it('is not drawn in the divider colour, which cannot be seen', () => {
    expect(ruleFor('.empty .big')).not.toContain('var(--panel-line)')
    // Stated so the number above is not mistaken for a preference: this is why.
    expect(contrast(PALETTE.panelLine, PALETTE.panel)).toBeLessThan(1.5)
  })
})

/**
 * A LOST PREVIEW MUST LOOK LOST. The badge is laid OVER the thumbnail rather than after it —
 * as a normal-flow block it followed an <img> that already fills the clipped 52px box, so it
 * began exactly at the clip edge and was 100% invisible, leaving the blank grey square
 * shotViewer.ts's docstring says must never happen.
 */
describe('the lost thumbnail badge', () => {
  it('is positioned over the image, not after it', () => {
    const rule = ruleFor('.item .thumb.shot.lost::after')
    expect(rule).toContain('position: absolute')
    expect(rule).toContain('inset: 0')
  })

  it('has a positioned ancestor to anchor to, which .item alone is not', () => {
    // `.item` is itself `position: relative`, so without this the badge would anchor to the
    // whole row instead of the 52px square.
    expect(ruleFor('.item .thumb.shot')).toContain('position: relative')
  })
})
