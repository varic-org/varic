/**
 * The short human label for an element, used in measurement copy ("gap 24px between .plan
 * and .plan") and in the region list.
 *
 * NOT the packet's selector. `selectorPath.buildSelectors` produces the thing a resolver
 * resolves; this produces the thing a designer reads, and conflating the two gets you either
 * an unreadable badge or an unusable selector.
 */
export function selectorOf(element: Element): string {
  const tag = element.tagName.toLowerCase()
  const id = element.getAttribute('id')
  if (id !== null && id !== '') return `${tag}#${id}`
  const testId = element.getAttribute('data-testid')
  if (testId !== null && testId !== '') return `${tag}[${testId}]`
  const raw = typeof element.className === 'string' ? element.className : ''
  const first = raw.split(/\s+/).filter((c) => c.length > 0)[0]
  return first === undefined ? tag : `${tag}.${first}`
}
