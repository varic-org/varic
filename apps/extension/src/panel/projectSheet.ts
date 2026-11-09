import { confirmFrame, cursorAt, projectInAct, sheetFrame, sheetRows } from './projectNotice'
import type { ProjectPick } from './projectNotice'

/**
 * The project picker's SURFACE: a dropdown anchored under the Connect control, in `#psheet`.
 *
 * A MENU, NOT A SHEET — changed after the first cut, and the change is only the frame.
 * It began as a clone of the branch picker's bottom sheet, which is the shape
 * a list of thousands needs; a handful of projects wants the thing every web dropdown is. The
 * rows, the filter, the messages and the whole state machine are untouched by that swap: what
 * moved is where it is positioned and that it no longer claims to be a modal.
 *
 * A SECOND HOST, NOT A SHARED ONE. The branch sheet lives in `#sheet`. The two are mutually
 * exclusive by the `SiteState` union — the branch sheet only exists on a `connected` site,
 * this one only on an `unconnected` one — so one host would provably be safe today. Two
 * modules writing the same `host.innerHTML` is a class of bug that is invisible right up
 * until the union changes, and one extra hidden div is cheaper than keeping that proof true.
 *
 * A CLONE OF branchSheet.ts, AND THAT IS A DEBT, RECORDED. The keyboard contract below
 * encodes four fixes that each cost a real bug — the memo written after the bail, the cursor
 * anchored by identity rather than index, Enter-from-the-filter-only, and closing by pressing
 * the close control — and a second copy will not receive the fifth. The right answer is one
 * shared primitive with the five differing pieces parameterised. It is NOT done here because
 * this module is reachable from no unit test (`vitest.config.ts` runs the `node` environment
 * with no renderer), so that refactor is verifiable only by `branch_pick_e2e.py` in a real
 * Chrome — and refactoring an untested keyboard contract without running it is worse than a
 * duplicate. Do the extraction as a pure move, prove it with that e2e, then delete this
 * paragraph.
 *
 * WHAT GENUINELY DIFFERS FROM THE BRANCH SHEET, beyond the id prefix:
 *  - `rows()` filters `:not([disabled])`, so the arrow keys and Enter skip a row that cannot
 *    be pressed. That is what makes Enter inert while an attach is in flight and after a 409.
 *  - The Tab cycle has THREE stops, because the Create control is focusable and sits outside
 *    the listbox. The arrow keys must never reach it: it opens a browser tab, and a filter
 *    that matched nothing would otherwise put an un-undoable action under the Enter key.
 *  - A newly drawn error scrolls the scroller to the top, or a designer who had scrolled
 *    never sees the message that just killed every row.
 */
const SHUT: ProjectPick = {
  list: { kind: 'closed' },
  attach: { kind: 'idle' },
  origin: '',
  confirmOrigin: '',
  onConfirmOrigin: () => undefined,
  filter: '',
  onFilter: () => undefined,
}

export interface ProjectSheetView {
  /** Draw whatever the picker's state says, including drawing nothing. Cheap when unchanged. */
  paint(pick: ProjectPick | undefined): void
}

export function createProjectSheet(
  host: HTMLElement,
  /** Looked up fresh on every close: the header line is rewritten on every repaint. */
  opener: () => HTMLElement | null,
): ProjectSheetView {
  let open = false
  /**
   * WHICH SURFACE IS UP. The host holds one of two completely different frames — the anchored
   * menu, or the confirm modal — and a change between them rewrites `host.innerHTML` wholesale.
   * Held as state rather than re-derived from the DOM so the rewrite happens exactly once per
   * transition; re-reading the DOM would rewrite on every repaint and take focus with it.
   */
  let mode: 'menu' | 'modal' | null = null
  /** What is on screen inside `#psRows`, so an unchanged keystroke rewrites nothing. */
  let drawn = ''
  /** Where the keyboard cursor is among the PRESSABLE rows on screen. -1 when there are none. */
  let active = -1
  /** The project the cursor is on, BY ID — an index cannot be trusted across a render. */
  let anchor = -1
  let pick: ProjectPick = SHUT

  const find = <T extends HTMLElement>(sel: string): T | null => host.querySelector<T>(sel)
  /**
   * The rows the keyboard may land on. `:not([disabled])` is the one real difference from the
   * branch sheet: with every row dead after a 409, `active` becomes -1 and Enter's existing
   * `row === undefined` bail handles it, so nothing has to special-case the blocked state.
   */
  const rows = (): HTMLElement[] =>
    Array.from(host.querySelectorAll<HTMLElement>('.bp-row:not([disabled])'))
  const idOf = (el: HTMLElement): number => projectInAct(el.dataset.siteAct ?? '') ?? -1

  const cursor = (): number => cursorAt(rows().map(idOf), anchor)

  /**
   * Move the cursor, clamped. `aria-activedescendant` rather than real focus, so the letters
   * a designer types after their first arrow key still reach the filter.
   */
  function mark(next: number): void {
    const all = rows()
    active = all.length === 0 ? -1 : Math.max(0, Math.min(next, all.length - 1))
    anchor = active === -1 ? -1 : idOf(all[active])
    for (const el of all) el.setAttribute('aria-selected', 'false')
    const input = find<HTMLInputElement>('#psFilter')
    if (input === null) return
    if (active === -1) {
      input.removeAttribute('aria-activedescendant')
      return
    }
    all[active].setAttribute('aria-selected', 'true')
    input.setAttribute('aria-activedescendant', all[active].id)
    all[active].scrollIntoView({ block: 'nearest' })
  }

  function drawRows(): void {
    const html = sheetRows(pick)
    if (html === drawn) return
    const box = find('#psRows')
    // THE MEMO IS WRITTEN AFTER THE BAIL, NOT BEFORE IT. Set first, a render that never
    // reached the DOM still counted as drawn — so the next legitimate render of that same
    // HTML was skipped.
    if (box === null) return
    const hadError = drawn.includes('ps-err')
    drawn = html
    box.innerHTML = html
    // A MESSAGE NOBODY CAN SEE IS NOT A MESSAGE. The block is at the top of the scroller and
    // the designer may have scrolled a long list; a 409 that kills every row below them has
    // to be the thing they are looking at.
    if (!hadError && html.includes('ps-err')) box.scrollTop = 0
    mark(cursor())
  }

  /**
   * Close by PRESSING A CONTROL, never by hiding ourselves. `open` lives in projectAction.ts;
   * a surface that hid itself would leave that module believing it is still open, and the
   * next Connect press would toggle it shut a second time and draw nothing.
   *
   * WHICH control depends on what is up, and both are real presses the designer could make:
   *  - the MODAL closes through its own Cancel, which returns to the menu with nothing sent
   *  - the MENU closes through the OPENER, whose `connect` act is the same toggle that opened
   *    it. The menu has no ✕ any more — a dropdown does not get one — so this is what
   *    Escape and an outside press route through. It is outside `host`, but panel.ts binds
   *    the delegated handler to `#project` as well, so the act still lands.
   */
  function shut(): void {
    const cancel = find<HTMLElement>('[data-site-act="project:cancel"]')
    if (cancel !== null) {
      cancel.click()
      return
    }
    opener()?.click()
  }

  host.addEventListener('input', (event) => {
    const input = event.target as HTMLInputElement
    if (input.id === 'psOrigin') {
      // The modal's editable origin. Straight through — see projectAction.onConfirmOrigin
      // for why this one deliberately does NOT repaint.
      pick.onConfirmOrigin(input.value)
      return
    }
    if (input.id !== 'psFilter') return
    // A KEYSTROKE PUTS THE CURSOR BACK ON THE TOP MATCH. This is the line that separates a
    // narrowing the designer asked for from a re-render they did not.
    anchor = -1
    // NOT OURS TO KEEP. The picker owns the text; the letter reaches the screen when
    // `onFilter`'s repaint hands us a pick carrying it.
    pick.onFilter(input.value)
  })

  host.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      shut()
      return
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      // THE ARROW KEYS NEVER REACH THE CREATE CONTROL. It is outside `#psRows` and outside the
      // listbox, so `rows()` cannot return it — which is the whole reason it is not row 0.
      event.preventDefault()
      mark(active + (event.key === 'ArrowDown' ? 1 : -1))
      return
    }
    // ENTER FROM THE FILTER ONLY. A control reached with the mouse or Tab has real focus and
    // Enter is already its own click; doing it again here would act twice.
    if (event.key === 'Enter' && (event.target as HTMLElement).id === 'psFilter') {
      const row = rows()[active]
      if (row === undefined) return
      event.preventDefault()
      row.click()
      return
    }
    if (event.key === 'Tab') {
      // A MODAL THAT LETS TAB WALK OUT is a modal in name only. The rows are `tabindex="-1"`
      // (the arrow keys are their navigation), so the cycle is the close, the Create control
      // and the filter — three stops here, where the branch sheet has two.
      // TWO SURFACES, TWO CYCLES. The modal traps between its own two buttons — it is a real
      // `aria-modal` dialog and Tab walking out of one is a dialog in name only. The menu
      // cycles the Create control and the filter; its rows are `tabindex="-1"` because the
      // arrow keys are their navigation, and it has no ✕ to include any more.
      const sel = mode === 'modal' ? '#psOrigin, .ps-cf-no, .ps-cf-go' : '#psNew, #psFilter'
      const stops = Array.from(host.querySelectorAll<HTMLElement>(sel))
      if (stops.length < 2) return
      const edge = event.shiftKey ? stops[0] : stops[stops.length - 1]
      if (document.activeElement !== edge) return
      event.preventDefault()
      ;(event.shiftKey ? stops[stops.length - 1] : stops[0]).focus()
    }
  })

  // OUTSIDE IS THE CATCHER, which is the whole viewport minus the menu. Handled here rather
  // than on `document`, so there is nothing left listening once the menu is gone.
  host.addEventListener('mousedown', (event) => {
    const hit = (event.target as HTMLElement).classList
    // THE MENU closes on an outside press, which is what a dropdown does. THE MODAL DOES NOT:
    // its scrim is there to say the panel is unavailable, and dismissing a question about an
    // irreversible write with a stray click is exactly the misclick the confirm exists to
    // catch. Cancel and Escape are its two ways out, both deliberate.
    if (!hit.contains('ps-catch')) return
    event.preventDefault()
    shut()
  })

  /**
   * Put the menu under the control that opened it — the one thing a dropdown must do that a
   * bottom sheet never had to.
   *
   * MEASURED, NOT GUESSED. The Connect button sits inline after "Project not connected" in a
   * flex header, so its x moves with that sentence and with the account button's width; a
   * hardcoded offset would be right on one build and wrong after the next copy change.
   *
   * CLAMPED TO THE PANEL. At 352px a 272px menu anchored to a button two thirds across would
   * hang off the right edge, and the panel cannot scroll sideways to reach it — so it slides
   * back to sit against the edge, which is what every menu does when it runs out of room.
   */
  function place(): void {
    const menu = find<HTMLElement>('.ps-menu')
    const button = opener()
    if (menu === null) return
    const pad = 8
    const width = menu.offsetWidth || 272
    const rect = button?.getBoundingClientRect()
    const viewport = document.documentElement.clientWidth
    // No button to measure (a repaint landed between the press and this frame): fall back to
    // the left gutter rather than to 0, which would sit the menu half off-screen.
    const wanted = rect === undefined ? pad : rect.left
    const left = Math.max(pad, Math.min(wanted, viewport - width - pad))
    menu.style.left = `${Math.round(left)}px`
    menu.style.top = `${Math.round((rect?.bottom ?? 52) + 6)}px`
  }

  return {
    paint(next) {
      pick = next ?? SHUT
      if (pick.list.kind === 'closed') {
        if (!open) return
        open = false
        mode = null
        host.hidden = true
        host.innerHTML = ''
        drawn = ''
        active = -1
        anchor = -1
        // FOCUS COMES BACK TO WHERE IT LEFT. Painted after the header was rewritten (see
        // panelView.site), so this is the live Connect button and not the one that was
        // replaced by the repaint that closed the menu.
        opener()?.focus()
        return
      }
      const want: 'menu' | 'modal' = pick.attach.kind === 'confirming' ? 'modal' : 'menu'
      if (!open || mode !== want) {
        open = true
        mode = want
        drawn = ''
        active = -1
        anchor = -1
        host.hidden = false
        if (want === 'modal' && pick.attach.kind === 'confirming') {
          host.innerHTML = confirmFrame(pick.confirmOrigin || pick.origin, pick.attach.project)
          // THE AFFIRMATIVE TAKES FOCUS, because this is a question and Enter must answer THIS
          // one. Left on the menu's filter, Enter would run the type-then-Enter path — which
          // picks a row — so the keyboard would answer "connect to this project?" by choosing
          // a different one.
          find<HTMLElement>('#psGo')?.focus()
          return
        }
        host.innerHTML = sheetFrame(pick.origin)
        // AFTER `hidden` IS CLEARED, never before: a hidden element measures 0 in every
        // dimension, so anchoring first would place the menu against the left gutter and
        // leave it there for the life of the open.
        place()
        // THE FILTER TAKES FOCUS, which is what makes the menu keyboard-drivable at all.
        find<HTMLInputElement>('#psFilter')?.focus()
      }
      // NOTHING TO REDRAW WHILE THE MODAL IS UP — it has no rows container, and its whole
      // content was written by the frame above.
      if (mode === 'modal') return
      drawRows()
    },
  }
}
