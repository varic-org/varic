import { block } from './popoverShell'
import { el } from './dom'
import type { Shell } from './popoverShell'
import type { TextChange } from '../capture/pickEntry'

/**
 * Text intent (§4.5). Chosen automatically when the element's OWN text is non-empty — an
 * element whose text comes from its children is a container, and offering to edit "its
 * string" would edit something that is not there.
 */

export const TEXT_HELP = 'Edit the text first — nothing has changed yet.'

export interface TextInit {
  shell: Shell
  current: string
  onChange(): void
}

export interface TextControls {
  read(): TextChange
  isChanged(): boolean
  focus(): void
}

export function buildTextControls(init: TextInit): TextControls {
  const current = el('div', 'field field--ro', init.current)
  current.title = init.current

  const input = el('textarea', 'field')
  input.rows = 2
  input.value = init.current
  input.spellcheck = false

  const grow = (): void => {
    input.style.height = 'auto'
    // 2 rows, auto-growing to 6. Past that it scrolls — long marketing copy must not push
    // the footer off the bottom of the viewport.
    input.style.height = `${Math.min(input.scrollHeight, 6 * 19 + 18)}px`
  }
  input.addEventListener('input', () => {
    grow()
    init.onChange()
  })
  // Plain Enter inserts a newline: the string may legitimately contain one. Cmd/Ctrl+Enter
  // commits, and Escape closes — both handled once, by the shell, from the bubbled event.
  // Nothing is stopped here: the document-level capture handler already ignores every event
  // whose composed path runs through our host (see pickController.isOurs).

  init.shell.content.append(block('CURRENTLY', current), block('CHANGE TO', input))

  return {
    read: () => ({ kind: 'text', from: init.current, to: input.value }),
    isChanged: () => input.value.trim() !== '' && input.value !== init.current,
    focus() {
      input.focus()
      // Pre-filled and fully selected, so typing replaces and editing is still possible.
      input.setSelectionRange(0, input.value.length)
      grow()
    },
  }
}
