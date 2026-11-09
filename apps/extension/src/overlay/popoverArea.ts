import { block, createShell } from './popoverShell'
import { commitReadiness } from '../capture/areaReadiness'
import { buildDisposition } from './popoverDisposition'
import { clear, el } from './dom'
import { placePopover } from './overlayGeometry'
import type { Box } from '../capture/elementWalk'
import type { Disposition } from '../capture/markIntent'

/**
 * The popover every AREA capture ends in — Region, and a measurement (two Shift-clicks in Pick).
 *
 * One implementation, because a popover per mode, each with its own commit rule, is that many places for the
 * Instruction/Note default, the Esc ladder and the "why is this disabled" helper to disagree.
 * A measurement's SHOULD BE stepper arrives through `extra`; nothing else about the form differs.
 */

export interface Fact {
  text: string
  /** measured = the browser read it. drawn = a hand produced it. absent = we could not. */
  kind: 'measured' | 'drawn' | 'absent'
}

export interface AreaExtra {
  label: string
  node: HTMLElement
  /** True once the designer has actually stated a value. */
  satisfied(): boolean
  /** The popover hands back its own re-check, so a stepper can enable the primary button. */
  attach?(sync: () => void): void
}

export interface AreaPopoverInit {
  layer: HTMLElement
  kind: string
  subject: string
  anchor: Box
  /** Default placement, when beside `anchor` is not it: a measurement stays clear of both
   *  its elements. Also what the handle's Home key returns to. */
  place?(node: HTMLElement): void
  factsLabel: string
  facts: Fact[]
  /** Region's "ALSO CAPTURED UNDER THE BOX" list, already built. */
  extraBlocks?: HTMLElement[]
  extra?: AreaExtra
  hasMeasurement: boolean
  textLabel: string
  placeholder: string
  onSubmit(result: { disposition: Disposition; note: string }): void
  onCancel(): void
  announce?(message: string): void
}

function factRow(label: string, facts: Fact[]): HTMLElement {
  const row = el('div', 'facts')
  for (const fact of facts) row.append(el('span', `fact fact--${fact.kind}`, fact.text))
  return block(label, row)
}

export interface AreaPopoverHandle {
  close(): void
}

export function openAreaPopover(init: AreaPopoverInit): AreaPopoverHandle {
  const shell = createShell({
    kind: init.kind,
    subject: init.subject,
    primaryLabel: 'Add change',
    secondaryLabel: 'Cancel',
    onPrimary: () => commit(),
    onSecondary: () => init.onCancel(),
    onEscape: () => init.onCancel(),
    announce: init.announce,
  })

  const text = el('textarea', 'field')
  text.rows = 3
  text.placeholder = init.placeholder
  text.spellcheck = false

  const disposition = buildDisposition({
    hasMeasurement: init.hasMeasurement,
    onChange: () => sync(),
  })

  if (init.facts.length > 0) shell.content.append(factRow(init.factsLabel, init.facts))
  for (const extra of init.extraBlocks ?? []) shell.content.append(extra)
  if (init.extra !== undefined) shell.content.append(block(init.extra.label, init.extra.node))
  shell.content.append(block('WHAT SHOULD HAPPEN', disposition.node))
  shell.content.append(block(init.textLabel, text))

  /** The rule itself is pure and lives in `capture/areaReadiness.ts`, where it is tested. */
  function readiness(): { ready: boolean; help: string | null } {
    return commitReadiness({
      disposition: disposition.value(),
      hasWords: text.value.trim() !== '',
      hasStepper: init.extra !== undefined,
      stepperMoved: init.extra?.satisfied() ?? false,
    })
  }

  function sync(): void {
    const state = readiness()
    shell.setPrimaryEnabled(state.ready)
    shell.setHelp(state.help)
  }

  function commit(): void {
    if (!readiness().ready) return
    init.onSubmit({ disposition: disposition.value(), note: text.value.trim() })
  }

  text.addEventListener('input', sync)
  init.extra?.attach?.(sync)
  sync()

  clear(init.layer)
  init.layer.append(shell.node)
  requestAnimationFrame(() => {
    shell.place(() => (init.place ?? ((node) => placePopover(node, init.anchor)))(shell.node))
    // Focus lands on the choice, not the text box: the disposition is the decision the
    // designer is here to make, and a focused textarea reads as "start typing" — which is
    // exactly the habit that produces "make this look better" as an Instruction.
    disposition.focus()
  })

  return {
    close() {
      clear(init.layer)
    },
  }
}
