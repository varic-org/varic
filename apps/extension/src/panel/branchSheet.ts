import { branchInAct, cursorAt, sheetFrame, sheetRows } from './branchNotice'
import type { BranchPick } from './branchNotice'

/**
 * The branch picker's SURFACE: a modal sheet over the whole panel, mounted in `#sheet`.
 *
 * WHY A SHEET AND NOT THE INLINE LIST IT REPLACES. The list lived inside the destination card,
 * scrolling at 196px in a 352px docked column — about seven rows of a repo that can have
 * hundreds, and the live demo repo already has sixteen. It had no way to search, and because
 * `#dest` is `aria-live="polite"` every open read the entire list out to a screen reader while
 * leaving focus behind on the `change` button. A sheet buys the width for a filter, and being a
 * real `role="dialog"` is what takes the list out of that live region.
 *
 * IT IS A VIEW, NOT A SECOND STATE MACHINE, and it is more of one than it used to be: the
 * FILTER TEXT has moved out too. It now rides on the `BranchPick` this module is painted with
 * (`pick.filter`) and every keystroke is forwarded to `pick.onFilter`, because what is typed
 * is a debounced REQUEST now — and a debounce in here would be covered by nothing but a real
 * Chrome (see below). What is left in this module is the keyboard cursor, which is
 * about pixels on screen and nothing else. Whether the picker is open belongs to
 * branchAction.ts, and which branch the build uses belongs to the PAGE. Closing is pressing
 * the close control, so it travels the same `data-site-act` delegation every other control in
 * the panel travels; nothing here flips a flag behind the state machine's back.
 *
 * NOT UNIT-TESTED, and that is the deliberate line this codebase already draws: `vitest.config`
 * runs the `node` environment with no renderer, so anything that DECIDES what a designer reads
 * lives in branchNotice.ts where a test can reach it, and what is left here is DOM plumbing
 * with no copy in it. `branch_pick_e2e.py` drives this file in a real Chrome.
 */
const SHUT: BranchPick = {
  chosen: '',
  list: { kind: 'closed' },
  filter: '',
  onFilter: () => undefined,
}

export interface BranchSheetView {
  /** Draw whatever the picker's state says, including drawing nothing. Cheap when unchanged. */
  paint(pick: BranchPick | undefined, defaultBranch: string): void
}

export function createBranchSheet(
  host: HTMLElement,
  /** Looked up fresh on every close: the card is rewritten on every repaint. */
  opener: () => HTMLElement | null,
): BranchSheetView {
  let open = false
  /** What is on screen inside `#bsRows`, so an unchanged keystroke rewrites nothing. */
  let drawn = ''
  /** Where the keyboard cursor is among the rows ON SCREEN. -1 when there are none. */
  let active = -1
  /**
   * The branch the cursor is on, BY NAME. `active` is an index into the DOM and cannot be
   * trusted across a render any more.
   *
   * THIS IS A WRONG-BRANCH BUG, not a cosmetic one. `drawRows` used to call `mark(0)` on every
   * render whose HTML differed, which was safe only while a keystroke was the sole thing that
   * could change the rows. A debounced whole-repo reply changes them too: type `log`, arrow
   * down twice to `feat/logout`, the reply lands and re-renders, the cursor snaps to row 0,
   * press Enter — and `feat/login` is chosen and stamped `branch_source: 'user_selected'`.
   * So the cursor names a branch, the index is re-derived after every render, and `''` means
   * "the top match", which is exactly what a KEYSTROKE resets it to.
   */
  let anchor = ''
  let pick: BranchPick = SHUT
  let fallback = ''

  const find = <T extends HTMLElement>(sel: string): T | null => host.querySelector<T>(sel)
  const rows = (): HTMLElement[] => Array.from(host.querySelectorAll<HTMLElement>('.bp-row'))
  /** A row's branch, read back out of the wire format `branchAct` put in. */
  const nameOf = (el: HTMLElement): string => branchInAct(el.dataset.siteAct ?? '') ?? ''

  /** Where `anchor` is now. The decision is `cursorAt`'s; reading the DOM is ours. */
  const cursor = (): number => cursorAt(rows().map(nameOf), anchor)

  /**
   * Move the cursor, clamped. `aria-activedescendant` rather than real focus, so the letters
   * a designer types after their first arrow key still reach the filter.
   */
  function mark(next: number): void {
    const all = rows()
    active = all.length === 0 ? -1 : Math.max(0, Math.min(next, all.length - 1))
    anchor = active === -1 ? '' : nameOf(all[active])
    for (let i = 0; i < all.length; i += 1) all[i].setAttribute('aria-selected', String(i === active))
    const input = find<HTMLInputElement>('#bsFilter')
    if (input === null) return
    if (active === -1) input.removeAttribute('aria-activedescendant')
    else {
      input.setAttribute('aria-activedescendant', all[active].id)
      all[active].scrollIntoView({ block: 'nearest' })
    }
  }

  function drawRows(): void {
    const html = sheetRows(pick.list, fallback, pick.chosen, pick.filter)
    if (html === drawn) return
    const box = find('#bsRows')
    // THE MEMO IS WRITTEN AFTER THE BAIL, NOT BEFORE IT. Set first, a render that never
    // reached the DOM still counted as drawn — so the next legitimate render of that same HTML
    // was skipped. Latent while only a keystroke could get here; a reply landing after
    // teardown is a second way in.
    if (box === null) return
    drawn = html
    box.innerHTML = html
    // THE TOP MATCH IS THE CURSOR after every narrowing, which is what makes type-then-Enter
    // the whole interaction — and `anchor` is '' after a keystroke for exactly that reason.
    // What it must NOT do is move the cursor on a render nobody asked for; see `anchor`.
    mark(cursor())
  }

  /**
   * Close by PRESSING THE CLOSE CONTROL, not by hiding ourselves. `open` lives in
   * branchAction.ts; a sheet that hid itself would leave that module believing it is still
   * open, and the next `change` press would toggle it shut a second time and draw nothing.
   */
  function shut(): void {
    find('#bsClose')?.click()
  }

  host.addEventListener('input', (event) => {
    const input = event.target as HTMLInputElement
    if (input.id !== 'bsFilter') return
    // A KEYSTROKE PUTS THE CURSOR BACK ON THE TOP MATCH. This is the line that separates a
    // narrowing the designer asked for from a re-render they did not — see `anchor`.
    anchor = ''
    // NOT OURS TO KEEP. The picker owns the text: it filters the loaded page locally AND
    // debounces it to the server, which searches every branch for the same substring, because
    // the loaded page caps at 300 and a real repo has thousands. The letter reaches the screen
    // when `onFilter`'s repaint hands us a pick carrying it — see branchAction.onFilter.
    pick.onFilter(input.value)
  })

  host.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      shut()
      return
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      mark(active + (event.key === 'ArrowDown' ? 1 : -1))
      return
    }
    // ENTER FROM THE FILTER ONLY. A row reached with the mouse has real focus and Enter is
    // already its own click; doing it again here would choose twice.
    if (event.key === 'Enter' && (event.target as HTMLElement).id === 'bsFilter') {
      const row = rows()[active]
      if (row === undefined) return
      event.preventDefault()
      row.click()
      return
    }
    if (event.key === 'Tab') {
      // A MODAL THAT LETS TAB WALK OUT is a modal in name only. The rows are `tabindex="-1"`
      // (the arrow keys are their navigation), so the cycle is the filter and the close.
      const stops = Array.from(host.querySelectorAll<HTMLElement>('#bsClose, #bsFilter'))
      if (stops.length < 2) return
      const edge = event.shiftKey ? stops[0] : stops[stops.length - 1]
      if (document.activeElement !== edge) return
      event.preventDefault()
      ;(event.shiftKey ? stops[stops.length - 1] : stops[0]).focus()
    }
  })

  // OUTSIDE IS THE SCRIM, which is the whole panel minus the dialog. Handled here rather than
  // on `document`, so there is nothing left listening once the sheet is gone.
  host.addEventListener('mousedown', (event) => {
    if (!(event.target as HTMLElement).classList.contains('bs-scrim')) return
    event.preventDefault()
    shut()
  })

  return {
    paint(next, defaultBranch) {
      pick = next ?? SHUT
      fallback = defaultBranch
      if (pick.list.kind === 'closed') {
        if (!open) return
        open = false
        host.hidden = true
        host.innerHTML = ''
        drawn = ''
        active = -1
        anchor = ''
        // FOCUS COMES BACK TO WHERE IT LEFT. Painted after the card was rewritten (see
        // panelView.site), so this is the live `change` button and not the one that was
        // replaced by the repaint that closed the sheet.
        opener()?.focus()
        return
      }
      if (!open) {
        open = true
        drawn = ''
        active = -1
        anchor = ''
        host.innerHTML = sheetFrame()
        host.hidden = false
        // THE FILTER TAKES FOCUS, which is the one thing this surface buys over the list it
        // replaces: a hundred-branch repo is a search box, not a scroller.
        find<HTMLInputElement>('#bsFilter')?.focus()
      }
      drawRows()
    },
  }
}
