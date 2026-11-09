import { boxOf, siblingGroup } from '../capture/elementWalk'
import { clear, el, truncateMiddle } from './dom'
import { formatSize, rectFromBox } from '../capture/measureGeometry'
import { placeBox, placeChip } from './overlayGeometry'
import type { SiblingGroup } from '../capture/elementWalk'

/**
 * The hover highlight, its tag chip, and the repeated-sibling pre-signal.
 *
 * The pre-signal is the reason the scope question works: every same-shape sibling is
 * outlined on hover, so the designer LEARNS the answer to "this one or all three?" before
 * being asked it. Showing the blast radius costs one dotted outline; describing it costs a
 * sentence the designer has to take on trust.
 */

export interface HighlightHandle {
  show(el: Element, options: { literal: boolean }): SiblingGroup
  hide(): void
  /** Reposition against already-measured boxes; called from the rAF loop, not on scroll. */
  reflow(): void
  /** §4.3 preview: dim the others, or flash all of them. */
  emphasise(mode: 'all' | 'one' | null): void
}

export function createHighlightLayer(layer: HTMLElement): HighlightHandle {
  let current: Element | null = null
  let group: SiblingGroup = { index: 0, count: 1, same_shape: false, elements: [] }
  const nodes: HTMLElement[] = []
  const chip = el('div', 'chip')

  const render = (): void => {
    if (current === null) return
    clear(layer)
    nodes.length = 0
    for (const sibling of group.elements) {
      if (sibling === current) continue
      const node = el('div', 'box box--sibling')
      placeBox(node, boxOf(sibling))
      layer.append(node)
      nodes.push(node)
    }
    const main = el('div', 'box box--hover')
    placeBox(main, boxOf(current))
    layer.append(main, chip)
    nodes.unshift(main)
    placeChip(chip, boxOf(current))
  }

  return {
    show(element, options) {
      current = element
      group = siblingGroup(element)
      clear(chip)
      const classes = Array.from(element.classList ?? [])
      const label = `${element.tagName.toLowerCase()}${classes.length > 0 ? '.' + classes[0] : ''}`
      chip.append(el('span', undefined, truncateMiddle(label, 44)))
      // The size rides the chip: hovering for a size was a mode of its own once.
      chip.append(el('span', 'chip__testid', formatSize(rectFromBox(boxOf(element)))))
      const testId = element.getAttribute('data-testid')
      if (testId !== null) chip.append(el('span', 'chip__testid', `data-testid="${truncateMiddle(testId, 24)}"`))
      // Alt is the escape hatch for a designer who really did mean the inner span; saying so
      // on the chip is what makes it discoverable rather than folklore.
      if (options.literal) chip.append(el('span', 'chip__testid', '· exact'))
      if (group.count >= 2) chip.append(el('span', 'chip__count', `× ${group.count}`))
      render()
      return group
    },
    hide() {
      current = null
      group = { index: 0, count: 1, same_shape: false, elements: [] }
      clear(layer)
    },
    reflow: render,
    emphasise(mode) {
      for (const node of nodes) {
        node.classList.remove('box--dim', 'box--flash')
      }
      if (mode === null) return
      for (let i = 1; i < nodes.length; i++) {
        nodes[i].classList.add(mode === 'one' ? 'box--dim' : 'box--flash')
      }
    },
  }
}
