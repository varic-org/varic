/**
 * The ONE deliberate write to the host page's DOM.
 *
 * Stepping a value writes it to the target's inline `style` so the designer sees the result
 * on the real page. That write is reverted on EVERY exit path — Cancel, Esc, the element
 * disappearing, and also after `Add change`, because the mark records an INTENT and leaving
 * the customer's page visually modified afterwards would be a lie about what happened.
 *
 * The original inline values are stored VERBATIM, including "was not set at all" (null), and
 * restored the same way: assuming the property was empty is how a page that had its own
 * inline style loses it.
 */
export interface Preview {
  set(property: string, value: string): void
  setMany(values: Record<string, string>): void
  revert(): void
}

const TRANSITION_OFF = 'none'

export function createPreview(target: HTMLElement): Preview {
  const original = new Map<string, { value: string; priority: string }>()
  let transitionSaved: { value: string; priority: string } | null = null

  const remember = (property: string): void => {
    if (original.has(property)) return
    original.set(property, {
      value: target.style.getPropertyValue(property),
      priority: target.style.getPropertyPriority(property),
    })
  }

  const suppressTransition = (): void => {
    if (transitionSaved !== null) return
    transitionSaved = {
      value: target.style.getPropertyValue('transition'),
      priority: target.style.getPropertyPriority('transition'),
    }
    // Important, because the page's own rule is very likely important too. Without this a
    // page that animates the property shows the designer a value sliding rather than the
    // value they chose.
    target.style.setProperty('transition', TRANSITION_OFF, 'important')
  }

  return {
    set(property, value) {
      suppressTransition()
      remember(property)
      target.style.setProperty(property, value, 'important')
    },
    setMany(values) {
      suppressTransition()
      for (const [property, value] of Object.entries(values)) {
        remember(property)
        target.style.setProperty(property, value, 'important')
      }
    },
    revert() {
      for (const [property, saved] of original) {
        target.style.removeProperty(property)
        if (saved.value !== '') target.style.setProperty(property, saved.value, saved.priority)
      }
      original.clear()
      if (transitionSaved !== null) {
        target.style.removeProperty('transition')
        if (transitionSaved.value !== '') {
          target.style.setProperty('transition', transitionSaved.value, transitionSaved.priority)
        }
        transitionSaved = null
      }
      // An element left with style="" keeps an empty attribute the page did not have. Some
      // CSS selects on [style]; remove it when we emptied it.
      if (target.getAttribute('style') === '') target.removeAttribute('style')
    },
  }
}
