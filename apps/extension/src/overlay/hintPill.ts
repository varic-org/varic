import { clear, el } from './dom'

/**
 * The top-centre hint pill every armed mode shows. One node, replaced in place — two pills
 * stacked is how a designer ends up reading last mode's instructions.
 */

export interface HintHandle {
  show(text: string, options?: { muted?: string }): void
  hide(): void
}

export function createHint(layer: HTMLElement): HintHandle {
  const node = el('div', 'hint surface')
  return {
    show(text, options = {}) {
      clear(node)
      node.append(el('span', undefined, text))
      if (options.muted !== undefined) node.append(el('span', 'hint__off', options.muted))
      if (!layer.contains(node)) layer.append(node)
    },
    hide() {
      node.remove()
    },
  }
}
