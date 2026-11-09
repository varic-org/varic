import { atClamp, clamp, formatValue, incrementFor, step } from '../capture/stepper'
import { button, clear, el } from './dom'
import { holdToRepeat } from './stepperHold'
import type { AreaExtra } from './popoverArea'
import type { Modifier } from '../capture/stepper'
import type { StyleChange } from '../capture/pickEntry'

/**
 * SHOULD BE (§6.6): a stepper, never a text box.
 *
 * The tool states what IS — a distance it measured — and the human states what SHOULD BE by
 * stepping it. A typed number is a guess, and eliminating guessed numbers is the entire
 * reason Measure exists.
 *
 * THE PROPERTY IS `distance`, NOT `gap`. The extension measured how far apart two edges are;
 * it did NOT determine which declaration produces that distance — it could be `gap`, a
 * margin, a padding or a grid track. Labelling it `gap` would hand the resolver a guess
 * dressed as a measurement, which is the one thing this packet must never do.
 */

export const DISTANCE_PROPERTY = 'distance'

export interface MeasureStepper extends AreaExtra {
  read(): StyleChange | null
}

export function buildMeasureStepper(original: number): MeasureStepper {
  const property = DISTANCE_PROPERTY
  const inc = incrementFor(property)
  const start = clamp(original, property)
  let current = start
  let notify: (() => void) | null = null

  const node = el('div', 'stepper')

  const nudge = (direction: 1 | -1, modifier: Modifier): void => {
    current = step(current, property, direction, modifier)
    render()
    notify?.()
  }

  function render(): void {
    clear(node)
    const minus = button('stepper__btn', '−', () => nudge(-1, 'none'))
    minus.setAttribute('aria-label', 'Decrease the distance')
    const plus = button('stepper__btn', '+', () => nudge(1, 'none'))
    plus.setAttribute('aria-label', 'Increase the distance')
    holdToRepeat(minus, (modifier) => nudge(-1, modifier))
    holdToRepeat(plus, (modifier) => nudge(1, modifier))
    minus.disabled = atClamp(current, property, -1)
    plus.disabled = atClamp(current, property, 1)

    const value = el('div', 'stepper__value')
    value.setAttribute('role', 'spinbutton')
    value.tabIndex = 0
    value.setAttribute('aria-valuenow', String(current))
    value.setAttribute('aria-valuemin', String(inc.min))
    value.setAttribute('aria-valuemax', String(inc.max))
    value.setAttribute('aria-valuetext', `${formatValue(current, property)}, was ${formatValue(start, property)}`)
    if (current !== start) value.append(el('span', 'stepper__old', formatValue(start, property)))
    value.append(el('span', undefined, formatValue(current, property)))
    const delta = Number((current - start).toFixed(inc.precision))
    if (delta !== 0) {
      value.append(el('span', 'stepper__delta', `${delta > 0 ? '+' : '−'}${Math.abs(delta)}`))
    }
    value.addEventListener('keydown', (event) => {
      const map: Record<string, [1 | -1, Modifier] | undefined> = {
        ArrowUp: [1, event.shiftKey ? 'fine' : 'none'],
        ArrowDown: [-1, event.shiftKey ? 'fine' : 'none'],
        PageUp: [1, 'coarse'],
        PageDown: [-1, 'coarse'],
      }
      const move = map[event.key]
      if (move !== undefined) {
        event.preventDefault()
        nudge(move[0], move[1])
        return
      }
      if (event.key === 'Home') {
        event.preventDefault()
        current = start
        render()
        notify?.()
      }
    })
    node.append(minus, value, plus)
  }
  render()

  return {
    label: 'SHOULD BE',
    node,
    satisfied: () => current !== start,
    attach(sync) {
      notify = sync
    },
    read() {
      if (current === start) return null
      return {
        kind: 'style',
        property,
        from: formatValue(start, property),
        to: formatValue(current, property),
        delta: Number((current - start).toFixed(inc.precision)),
      }
    },
  }
}
