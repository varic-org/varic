import { STYLE_HELP, buildStyleControls } from './popoverStyle'
import { TEXT_HELP, buildTextControls } from './popoverText'
import { buildScopeControls } from './popoverScope'
import { button, clear, el } from './dom'
import { boxOf } from '../capture/elementWalk'
import { createShell } from './popoverShell'
import { placePopover } from './overlayGeometry'
import type { CaptureResult } from '../capture/targetCapture'
import type { Degradation } from '../capture/degradation'
import type { PickChange, PickScope, PickSubmission, ScopeAnswer } from '../capture/pickEntry'
import type { Preview } from './livePreview'
import type { Shell } from './popoverShell'

/**
 * The popover sequence for one pick: SCOPE (only when there is a real choice) -> INTENT.
 *
 * The scope step comes FIRST and is its own step, not a control tucked inside the intent
 * form, because it is the question whose answer is unrecoverable later (plan §5.1). The
 * chosen answer then rides along as an editable chip, never as a silent default.
 */

export interface PickPopoverInit {
  layer: HTMLElement
  element: Element
  captured: CaptureResult
  degradation: Degradation | null
  preview: Preview
  askScope: boolean
  onEmphasise(mode: 'all' | 'one' | null): void
  onSubmit(submission: PickSubmission): void
  onCancel(): void
  onToast(message: string): void
  announce(message: string): void
  /** Hand the pick over to Region — the rescue every degradation offers when the picker
   *  cannot see inside the element. Region exists; this used to be a dead button. */
  onRegion(): void
}

/** Every degradation offers one of exactly two rescues. Both are built now. */
const TEXT_PRIMARY = 'Edit the text'

export const SHIFT_TIP = ['Space between two things? ', 'Shift', '-click the other one.'] as const

/** The one line that teaches the measurement: last block of every pick shell. */
function shiftTip(): HTMLElement {
  const [before, key, after] = SHIFT_TIP
  const tip = el('p', 'pop__tip')
  tip.append(before, el('span', 'kbd', key), after)
  const wrap = el('div', 'pop__block')
  wrap.append(tip)
  return wrap
}

export interface PickPopoverHandle {
  close(): void
  /** Unsaved steps or text. A measurement may not start over them. */
  isChanged(): boolean
}

export function openPickPopover(init: PickPopoverInit): PickPopoverHandle {
  const { capture } = init.captured
  const subject = capture.selectors.css_stable ?? capture.selectors.css
  let scope: ScopeAnswer = {
    scope: 'one',
    count: capture.siblings.count,
    index: capture.siblings.index,
    asked: false,
  }

  // A pick opens up to three shells in turn (degraded -> intent, scope -> intent), each a new
  // node. Where the designer dragged the popover is carried from one to the next, or
  // answering the scope question would snap it back over what they moved it off.
  let current: Shell | null = null
  let changed: () => boolean = () => false

  const place = (shell: Shell): void => {
    const carried = current?.moved() ?? null
    current = shell
    changed = () => false
    shell.content.append(shiftTip())
    clear(init.layer)
    init.layer.append(shell.node)
    // One frame, so the popover has a measured height to place against.
    requestAnimationFrame(() => {
      shell.place(() => placePopover(shell.node, boxOf(init.element)), carried)
      shell.focusFirst()
    })
  }

  const openDegraded = (degradation: Degradation): void => {
    const shell = createShell({
      kind: degradation.chip,
      subject,
      degraded: true,
      primaryLabel: degradation.primary,
      secondaryLabel: degradation.secondary,
      // R6: every failure ends in something to press, and the thing it presses must WORK.
      // This fired one message for BOTH primaries — so a designer who clicked "Edit the
      // text" was told Region was not built, which was wrong twice over: it is not what
      // they pressed, and Region has been built since the wave after this was written.
      onPrimary: () => {
        if (degradation.primary === TEXT_PRIMARY) {
          openIntent()
          return
        }
        init.onRegion()
      },
      onSecondary: () => init.onCancel(),
      onEscape: () => init.onCancel(),
      announce: init.announce,
    })
    shell.content.append(el('p', 'pop__body', degradation.body))
    place(shell)
  }

  const openIntent = (): void => {
    const useText = capture.text.own !== '' && init.element.children.length === 0
    const shell = createShell({
      kind: useText ? 'TEXT' : 'SPACING',
      subject,
      primaryLabel: 'Add change',
      secondaryLabel: 'Cancel',
      onPrimary: () => submit(),
      onSecondary: () => init.onCancel(),
      onEscape: () => init.onCancel(),
      announce: init.announce,
    })

    const sync = (): void => {
      shell.setPrimaryEnabled(controls.isChanged())
    }
    const controls = useText
      ? buildTextControls({ shell, current: capture.text.own, onChange: sync })
      : buildStyleControls({
          shell,
          computed: capture.computed,
          rules: capture.matched_rules,
          preview: init.preview,
          onChange: sync,
        })

    if (scope.asked) shell.content.append(scopeChip())
    shell.setHelp(useText ? TEXT_HELP : STYLE_HELP)
    shell.setPrimaryEnabled(false)

    function submit(): void {
      const change = controls.read() as PickChange | null
      if (change === null) return
      init.onSubmit({ capture, change, scope, caps: init.captured.caps })
    }

    place(shell)
    changed = () => controls.isChanged()
    requestAnimationFrame(() => controls.focus())
  }

  const scopeChip = (): HTMLElement => {
    const wrap = el('div', 'pop__block')
    const chip = el('span', 'scope-chip', `⟳ applies to ${scope.scope === 'all' ? `all ${scope.count}` : 'this one'}`)
    const change = button('link', 'change', () => openScope())
    wrap.append(chip, ' ', change)
    return wrap
  }

  const openScope = (): void => {
    const shell = createShell({
      kind: 'SCOPE',
      subject,
      primaryLabel: 'Cancel',
      secondaryLabel: 'Cancel',
      onPrimary: () => init.onCancel(),
      onSecondary: () => init.onCancel(),
      onEscape: () => init.onCancel(),
      announce: init.announce,
    })
    // Two neutral buttons live in the body; the footer keeps only the Cancel escape hatch,
    // so nothing in the layout implies one of the two answers is the expected one.
    shell.primary.remove()
    shell.secondary.className = 'link'
    shell.secondary.style.marginLeft = 'auto'
    shell.content.append(
      buildScopeControls({
        count: scope.count,
        index: scope.index,
        onPreview: (mode) => init.onEmphasise(mode),
        onChoose: (chosen: PickScope) => {
          scope = { ...scope, scope: chosen, asked: true }
          init.onEmphasise(null)
          openIntent()
        },
      }),
    )
    place(shell)
  }

  if (init.degradation !== null) openDegraded(init.degradation)
  else if (init.askScope) openScope()
  else openIntent()

  return {
    close() {
      init.onEmphasise(null)
      clear(init.layer)
    },
    isChanged: () => changed(),
  }
}
