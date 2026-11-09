import { GRIP_LABEL, attachDrag } from './popoverDrag'
import { button, el, trapFocus, truncateMiddle } from './dom'
import type { Pos } from './popoverDrag'

/**
 * The shell every popover uses (§4.4). One implementation, because four popovers with four
 * footers is four places for the Esc ladder, the focus trap and the "why is this disabled"
 * helper line to disagree.
 *
 * AND ONE PLACE FOR DRAGGING. Every popover covers the page it describes, so every one of
 * them — pick, distance, region — moves by the drag handle in its header (`popoverDrag.ts`).
 */

export interface ShellInit {
  kind: string
  /** The selector or label in the header row. */
  subject: string
  /** Grey chip = "I could not do the good thing here". The designer learns it in one exposure. */
  degraded?: boolean
  primaryLabel: string
  secondaryLabel: string
  onPrimary(): void
  onSecondary(): void
  onEscape(): void
  /** The screen-reader line. A moved popover says so. */
  announce?(message: string): void
}

export interface Shell {
  node: HTMLElement
  content: HTMLElement
  primary: HTMLButtonElement
  secondary: HTMLButtonElement
  /**
   * A disabled primary button with no explanation is a dead end, so the helper line is
   * present from the moment the popover opens — not on hover, and not as a toast after the
   * click, which teaches by punishment (§9.2).
   */
  setHelp(text: string | null): void
  setPrimaryEnabled(enabled: boolean): void
  focusFirst(): void
  /**
   * Put the popover on screen: by `home` (default placement, also what the handle's Home key
   * returns to — a function, so it is beside the selection as it is NOW, not as it was when
   * the popover opened), or at `carried` when the designer had already dragged the shell this
   * one replaces. Once moved it is never placed by default again.
   */
  place(home: () => void, carried?: Pos | null): void
  /** Where the designer dragged it, or null while it sits where it was placed. */
  moved(): Pos | null
}

export function createShell(init: ShellInit): Shell {
  const node = el('div', 'pop surface')
  node.setAttribute('role', 'dialog')
  node.setAttribute('aria-modal', 'true')

  const head = el('div', 'pop__head')
  const kind = el('span', init.degraded === true ? 'pop__kind pop__kind--degraded' : 'pop__kind', init.kind)
  const headId = `vp-head-${Math.random().toString(36).slice(2, 8)}`
  kind.id = headId
  node.setAttribute('aria-labelledby', headId)
  const subject = el('span', 'pop__sel', truncateMiddle(init.subject, 44))
  subject.title = init.subject
  // THE DRAG HANDLE, and the only part of the header that drags. A real button, so the
  // popover can be moved from the keyboard too. First in the tab order, last in the row;
  // `focusFirst` skips it, so opening a popover lands where it always did.
  const grip = el('button', 'pop__grip', '⠿')
  grip.type = 'button'
  grip.setAttribute('aria-label', GRIP_LABEL)
  grip.title = 'Drag to move'
  head.append(kind, subject, grip)
  let home: () => void = () => undefined
  const drag = attachDrag({
    node,
    grip,
    home: () => home(),
    announce: (message) => init.announce?.(message),
  })

  const content = el('div', 'pop__content')
  const help = el('div', 'pop__help')
  help.style.display = 'none'

  const foot = el('div', 'pop__foot')
  const secondary = button('btn btn--secondary', init.secondaryLabel, init.onSecondary)
  const primary = button('btn btn--primary', init.primaryLabel, init.onPrimary)
  foot.append(secondary, primary)

  node.append(head, content, help, foot)

  node.addEventListener('keydown', (event) => {
    trapFocus(node, event)
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      init.onEscape()
      return
    }
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey) && !primary.disabled) {
      event.preventDefault()
      event.stopPropagation()
      init.onPrimary()
    }
  })

  return {
    node,
    content,
    primary,
    secondary,
    setHelp(text) {
      help.textContent = text ?? ''
      help.style.display = text === null ? 'none' : 'block'
    },
    setPrimaryEnabled(enabled) {
      primary.disabled = !enabled
    },
    focusFirst() {
      const first = node.querySelector<HTMLElement>(
        'textarea, .stepper__btn, .btn--neutral, button:not(.pop__grip)',
      )
      first?.focus()
    },
    place(placer, carried = null) {
      home = placer
      if (carried === null) home()
      else drag.moveTo(carried)
    },
    moved: drag.moved,
  }
}

/** A labelled block: the uppercase label plus whatever control it names. */
export function block(label: string, control: HTMLElement): HTMLElement {
  const wrap = el('div', 'pop__block')
  wrap.append(el('span', 'pop__label', label), control)
  return wrap
}
