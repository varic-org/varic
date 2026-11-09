import { ordinal } from '../capture/elementWalk'
import { button, el } from './dom'
import type { PickScope } from '../capture/pickEntry'

/**
 * The sibling question, asked AT PICK TIME (plan §5.1).
 *
 * "This one, or all N?" is asked while the designer is still looking at the page, because
 * that context is gone the moment the packet ships and no amount of agent cleverness
 * recovers it. Asking later is asking someone who has closed the tab.
 *
 * NEITHER BUTTON IS PRIMARY. This is a question with two right answers, and styling one as
 * primary is a thumb on the scale. Hovering or focusing either one shows the blast radius on
 * the page rather than describing it — the caller wires `onPreview`.
 */

export const CAUTION_THRESHOLD = 12
export const CAUTION_COPY =
  'That is a lot of elements. If they are not all meant to change, pick just this one.'

export interface ScopeInit {
  count: number
  /** 0-based position in the same-shape group. */
  index: number
  onPreview(scope: PickScope | null): void
  onChoose(scope: PickScope): void
}

/** "This is the 2nd of 3 identical elements." — §4.3, with "almost certainly" retained. */
export function scopeSentence(index: number, count: number): string {
  return `This is the ${ordinal(index + 1)} of ${count} identical elements.`
}

export function scopeExplanation(count: number): string {
  return `In code that is almost certainly one component rendered ${count} times.`
}

export function buildScopeControls(init: ScopeInit): HTMLElement {
  const wrap = el('div')

  const sentence = el('p', 'pop__body')
  const strong = el('strong', undefined, `${ordinal(init.index + 1)} of ${init.count}`)
  sentence.append('This is the ', strong, ' identical elements. ', scopeExplanation(init.count))
  wrap.append(sentence)

  const seg = el('div', 'seg')
  seg.setAttribute('role', 'radiogroup')
  seg.setAttribute('aria-label', `Does this change apply to one element or all ${init.count}?`)
  seg.style.marginTop = '12px'

  const one = button('btn btn--neutral', 'Just this one', () => init.onChoose('one'))
  const all = button('btn btn--neutral', `All ${init.count}`, () => init.onChoose('all'))
  for (const [node, scope] of [[one, 'one'], [all, 'all']] as [HTMLButtonElement, PickScope][]) {
    node.setAttribute('role', 'radio')
    node.setAttribute('aria-checked', 'false')
    node.addEventListener('pointerenter', () => init.onPreview(scope))
    node.addEventListener('focus', () => init.onPreview(scope))
    node.addEventListener('pointerleave', () => init.onPreview(null))
    node.addEventListener('blur', () => init.onPreview(null))
  }
  seg.append(one, all)
  wrap.append(seg)

  if (init.count > CAUTION_THRESHOLD) {
    wrap.append(el('div', 'pop__warn', CAUTION_COPY))
  }
  return wrap
}
