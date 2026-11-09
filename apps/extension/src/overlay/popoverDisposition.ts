import { DISPOSITION_LABEL, INSTRUCTION, NOTE, cautionFor, defaultDisposition } from '../capture/markIntent'
import { el } from './dom'
import type { Disposition } from '../capture/markIntent'

/**
 * Instruction vs Note only (§7.3), the unmissable version.
 *
 * Two radio cards ABOVE the text field, not a 30px segmented control below it. This is the
 * control that decides whether an agent writes code; giving it the same weight as the rest of
 * the form is how a scribble ends up as a diff nobody asked for.
 *
 * The default is not a preference — it is derived from whether the mark carries a measured
 * fact (`markIntent.defaultDisposition`), and the caution row appears BEFORE the commit
 * rather than as a toast after it.
 */

export interface DispositionInit {
  hasMeasurement: boolean
  onChange(value: Disposition): void
}

export interface DispositionControls {
  node: HTMLElement
  value(): Disposition
  focus(): void
}

function card(
  option: typeof INSTRUCTION | typeof NOTE,
  onPick: (value: Disposition) => void,
): HTMLButtonElement {
  const node = el('button', 'card')
  node.type = 'button'
  node.setAttribute('role', 'radio')
  node.setAttribute('aria-checked', 'false')
  node.dataset.value = option.value
  const text = el('span')
  text.append(el('span', 'card__title', option.title), el('span', 'card__sub', option.subtitle))
  node.append(el('span', 'card__dot'), text)
  node.addEventListener('click', (event) => {
    event.preventDefault()
    event.stopPropagation()
    onPick(option.value)
  })
  return node
}

export function buildDisposition(init: DispositionInit): DispositionControls {
  let value: Disposition = defaultDisposition(init.hasMeasurement)

  const wrap = el('div')
  const group = el('div', 'cards')
  group.setAttribute('role', 'radiogroup')
  group.setAttribute('aria-label', DISPOSITION_LABEL)
  const caution = el('div', 'pop__warn')

  const pick = (next: Disposition): void => {
    value = next
    render()
    init.onChange(value)
  }

  const cards = [card(INSTRUCTION, pick), card(NOTE, pick)]
  group.append(...cards)
  wrap.append(group, caution)

  function render(): void {
    for (const node of cards) node.setAttribute('aria-checked', String(node.dataset.value === value))
    const text = cautionFor(value, init.hasMeasurement)
    caution.textContent = text === null ? '' : `! ${text}`
    caution.style.display = text === null ? 'none' : 'block'
  }
  render()

  return {
    node: wrap,
    value: () => value,
    focus: () => cards[value === 'instruction' ? 0 : 1].focus(),
  }
}
