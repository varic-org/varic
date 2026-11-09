/**
 * The three lines of DOM plumbing every overlay surface repeats.
 *
 * `textContent` only — there is no innerHTML anywhere in this overlay, and there must not
 * be: every string that reaches it (a selector, an element's own text, a stylesheet host)
 * comes from the customer's page, and the page is exactly the place an attacker's string
 * would come from.
 */
export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag)
  if (className !== undefined) node.className = className
  if (text !== undefined) node.textContent = text
  return node
}

export function button(className: string, label: string, onClick: () => void): HTMLButtonElement {
  const node = el('button', className, label)
  node.type = 'button'
  node.addEventListener('click', (event) => {
    event.preventDefault()
    event.stopPropagation()
    onClick()
  })
  return node
}

export function clear(node: HTMLElement): void {
  while (node.firstChild !== null) node.removeChild(node.firstChild)
}

export function truncateMiddle(value: string, max: number): string {
  if (value.length <= max) return value
  return value.slice(0, max - 1) + '…'
}

/**
 * Tab cycles inside the popover and never escapes into the customer's page — moving focus
 * into their DOM is how a designer ends up typing into their search box.
 */
export function trapFocus(container: HTMLElement, event: KeyboardEvent): void {
  if (event.key !== 'Tab') return
  const focusable = Array.from(
    container.querySelectorAll<HTMLElement>('button:not([disabled]), textarea, [tabindex="0"]'),
  )
  if (focusable.length === 0) return
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  const active = container.getRootNode() as ShadowRoot
  const current = active.activeElement
  if (event.shiftKey && current === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && current === last) {
    event.preventDefault()
    first.focus()
  }
}
