import { BOX_SIDES } from '../capture/longhand'
import { NOT_AUTHORED_TITLE, propertyOptions, stepperLabel } from '../capture/styleProperties'
import { SIDED_PROPERTIES, formatValue, incrementFor, parseValue, toCssValue } from '../capture/stepper'
import { block } from './popoverShell'
import { button, clear, el } from './dom'
import { holdToRepeat } from './stepperHold'
import type { Modifier } from '../capture/stepper'
import type { Preview } from './livePreview'
import type { PropertyOption } from '../capture/styleProperties'
import type { Shell } from './popoverShell'
import { declarationsFrom } from './styleDeclarations'
import type { EditView } from './styleDeclarations'
import type { StyleChange } from '../capture/pickEntry'
import type { MatchedRule } from '../types/target'

/**
 * Style intent (§4.6): a STEPPER on one property. Never a free-text numeric box, and none
 * may be added — the tool states what IS, the human states what SHOULD BE, and a typed
 * number is the guess this whole product exists to eliminate.
 */

export const STYLE_HELP = 'Step the value first — nothing has changed yet.'

export interface StyleInit {
  shell: Shell
  computed: Record<string, string>
  rules: MatchedRule[]
  preview: Preview
  onChange(): void
}

export interface StyleControls {
  read(): StyleChange | null
  isChanged(): boolean
  focus(): void
}

/** One property the designer has touched. Kept even while they are editing another. */
interface Edit {
  option: PropertyOption
  side: string
  /** Captured ONCE on open and never re-read, so ten steps still read `16px → 24px`. */
  original: number[]
  current: number[]
}

interface State {
  /**
   * EVERY property touched this visit, keyed by name.
   *
   * It was one property, and switching to another silently threw the previous edit away —
   * `revert()` on the preview and a fresh `current` from the element. A designer who nudged
   * padding, moved to margin and pressed Add change got only the margin, with nothing
   * anywhere saying the padding had been discarded. One mark should carry every change the
   * designer made to that element, which is also the shape a DevTools capture already has.
   */
  edits: Map<string, Edit>
  /** The one being stepped right now. Always present in `edits`. */
  active: string
}

function valuesFor(option: PropertyOption, side: string): number[] {
  if (option.sides !== undefined && side === 'all') {
    return BOX_SIDES.map((s) => parseValue(option.sides?.[s] ?? '0', option.property)?.n ?? 0)
  }
  if (option.sides !== undefined) {
    return [parseValue(option.sides[side] ?? '0', option.property)?.n ?? 0]
  }
  return [parseValue(option.current, option.property)?.n ?? 0]
}

function display(values: number[], property: string): string {
  return [...new Set(values.map((v) => formatValue(v, property)))].join(' ')
}

export function buildStyleControls(init: StyleInit): StyleControls {
  const options = propertyOptions(init.computed, init.rules)
  const editFor = (option: PropertyOption, side = 'all'): Edit => ({
    option,
    side,
    original: valuesFor(option, side),
    current: valuesFor(option, side),
  })

  const state: State = {
    edits: new Map([[options[0].property, editFor(options[0])]]),
    active: options[0].property,
  }
  /** The edit being stepped. Never undefined: `active` is only ever set to a key we put in. */
  const live = (): Edit => state.edits.get(state.active) as Edit
  /** Hand-typed declarations, kept apart from the stepped ones: they have no `original`. */
  const manual = new Map<string, string>()

  const propertyRow = el('div', 'row')
  const sidesBlock = el('div', 'pop__block')
  const stepper = el('div', 'stepper')
  const stepperBlock = block('GAP', stepper)
  const stepperLabelNode = stepperBlock.querySelector('.pop__label') as HTMLElement

  /**
   * Preview EVERY edit, not just the one being stepped.
   *
   * Reverting first and re-applying the whole set is what makes switching property
   * non-destructive: the element ends up showing the sum of what the designer has done,
   * which is what they will get, rather than only the last thing they touched.
   */
  const applyPreview = (): void => {
    init.preview.revert()
    const all: Record<string, string> = {}
    for (const edit of state.edits.values()) {
      const property = edit.option.property
      if (edit.option.sides !== undefined) {
        const sides = edit.side === 'all' ? BOX_SIDES : [edit.side as (typeof BOX_SIDES)[number]]
        for (const [i, s] of sides.entries()) {
          all[`${property}-${s}`] = toCssValue(edit.current[edit.side === 'all' ? i : 0], property)
        }
      } else {
        all[property] = toCssValue(edit.current[0], property)
      }
    }
    for (const [property, value] of manual) all[property] = value
    init.preview.setMany(all)
  }

  const renderStepper = (): void => {
    clear(stepper)
    const property = live().option.property
    stepperLabelNode.textContent = stepperLabel(live().option, live().side).toUpperCase()
    const inc = incrementFor(property)
    const changed = display(live().current, property) !== display(live().original, property)

    const minus = button('stepper__btn', '−', () => nudge(-1, 'none'))
    minus.setAttribute('aria-label', `Decrease ${property}`)
    const plus = button('stepper__btn', '+', () => nudge(1, 'none'))
    plus.setAttribute('aria-label', `Increase ${property}`)
    holdToRepeat(minus, (modifier) => nudge(-1, modifier))
    holdToRepeat(plus, (modifier) => nudge(1, modifier))
    minus.disabled = live().current.every((v) => v <= inc.min)
    plus.disabled = live().current.every((v) => v >= inc.max)

    const value = el('div', 'stepper__value')
    value.setAttribute('role', 'spinbutton')
    value.tabIndex = 0
    value.setAttribute('aria-valuenow', String(live().current[0]))
    value.setAttribute('aria-valuemin', String(inc.min))
    value.setAttribute('aria-valuemax', String(inc.max))
    value.setAttribute(
      'aria-valuetext',
      `${display(live().current, property)}, was ${display(live().original, property)}`,
    )
    if (changed) value.append(el('span', 'stepper__old', display(live().original, property)))
    value.append(el('span', undefined, display(live().current, property)))
    const delta = live().current[0] - live().original[0]
    if (delta !== 0) {
      value.append(el('span', 'stepper__delta', `${delta > 0 ? '+' : '−'}${Math.abs(delta)}`))
    }
    value.addEventListener('keydown', (event) => {
      const map: Record<string, [1 | -1, Modifier] | undefined> = {
        ArrowUp: [1, 'none'],
        ArrowDown: [-1, 'none'],
        PageUp: [1, 'coarse'],
        PageDown: [-1, 'coarse'],
      }
      const move = map[event.key]
      if (move !== undefined) {
        event.preventDefault()
        nudge(move[0], move[1])
        return
      }
      if (event.key === 'Home') {
        event.preventDefault()
        live().current = [...live().original]
        applyPreview()
        renderStepper()
        init.onChange()
      }
    })
    stepper.append(minus, value, plus)
  }

  const nudge = (direction: 1 | -1, modifier: Modifier): void => {
    const property = live().option.property
    const inc = incrementFor(property)
    const amount = (modifier === 'fine' ? inc.fine : modifier === 'coarse' ? inc.coarse : inc.step) * direction
    // Every side moves by the SAME delta, preserving the difference: `21px 19px` +4 is
    // `25px 23px`, never flattened to one number.
    live().current = live().current.map((v) =>
      Math.min(inc.max, Math.max(inc.min, Number((v + amount).toFixed(inc.precision)))),
    )
    applyPreview()
    renderStepper()
    init.onChange()
  }

  const renderSides = (): void => {
    clear(sidesBlock)
    if (!SIDED_PROPERTIES.includes(live().option.property)) return
    const row = el('div', 'row')
    for (const side of ['all', ...BOX_SIDES]) {
      const node = button('row__btn', side, () => {
        live().side = side
        live().original = valuesFor(live().option, side)
        live().current = [...live().original]
        renderSides()
        renderStepper()
        init.onChange()
      })
      node.setAttribute('aria-pressed', String(side === live().side))
      row.append(node)
    }
    sidesBlock.append(el('span', 'pop__label', 'SIDES'), row)
  }

  /**
   * Switch which property is being stepped. NOTHING is discarded.
   *
   * A property touched earlier keeps its edit and is restored exactly as it was left; one
   * touched for the first time starts from the element's own value.
   */
  const selectOption = (option: PropertyOption): void => {
    if (!state.edits.has(option.property)) {
      state.edits.set(option.property, editFor(option))
    }
    state.active = option.property
    renderProperties()
    renderSides()
    renderStepper()
    applyPreview()
    init.onChange()
  }

  function renderProperties(): void {
    clear(propertyRow)
    for (const option of options) {
      const node = button(
        option.authored ? 'row__btn' : 'row__btn row__btn--unset',
        option.property,
        () => selectOption(option),
      )
      node.setAttribute('aria-pressed', String(option.property === live().option.property))
      // A PENDING EDIT IS MARKED. Accumulating properties silently would be no better than
      // discarding them silently — the designer has to be able to see that padding is still
      // in the mark while they are stepping margin.
      const edit = state.edits.get(option.property)
      const pending =
        edit !== undefined &&
        display(edit.current, option.property) !== display(edit.original, option.property)
      if (pending) {
        node.classList.add('row__btn--edited')
        node.title = `${display(edit.original, option.property)} → ${display(edit.current, option.property)} (in this change)`
      } else if (!option.authored) {
        node.title = NOT_AUTHORED_TITLE
      }
      propertyRow.append(node)
    }
  }

  /**
   * A property the picker did not offer, typed in.
   *
   * WHY IT DOES NOT CHANGE THE EVIDENCE CLASS. Typing `border-radius` says what the designer
   * wants done; it says nothing about whether the element can be found in the source, which
   * is what the band measures. Letting a typed property raise the band would put a guess
   * into a pull request unflagged — the one failure this whole surface is built to avoid.
   * A manual declaration rides the same mark, with the same evidence, marked `manual` so the
   * corpus can tell the two apart later.
   */
  const manualRow = el('div', 'row')
  const nameInput = document.createElement('input')
  nameInput.className = 'pop__input'
  nameInput.placeholder = 'property'
  nameInput.setAttribute('aria-label', 'Property name')
  const valueInput = document.createElement('input')
  valueInput.className = 'pop__input'
  valueInput.placeholder = 'value'
  valueInput.setAttribute('aria-label', 'Property value')

  const addManual = (): void => {
    const property = nameInput.value.trim().toLowerCase()
    const value = valueInput.value.trim()
    if (property === '' || value === '') return
    manual.set(property, value)
    nameInput.value = ''
    valueInput.value = ''
    renderManual()
    applyPreview()
    init.onChange()
  }
  const addBtn = button('row__btn', 'Add', addManual)
  for (const input of [nameInput, valueInput]) {
    input.addEventListener('keydown', (event) => {
      if ((event as KeyboardEvent).key === 'Enter') {
        event.preventDefault()
        addManual()
      }
    })
  }
  const manualList = el('div', 'row')
  function renderManual(): void {
    clear(manualList)
    for (const [property, value] of manual) {
      const chip = button('row__btn row__btn--edited', `${property}: ${value} ×`, () => {
        manual.delete(property)
        renderManual()
        applyPreview()
        init.onChange()
      })
      chip.title = 'Remove this property from the change'
      manualList.append(chip)
    }
  }

  renderProperties()
  renderSides()
  renderStepper()
  renderManual()
  manualRow.append(nameInput, valueInput, addBtn)
  init.shell.content.append(
    block('PROPERTY', propertyRow),
    sidesBlock,
    stepperBlock,
    block('OR TYPE ONE', manualRow),
    manualList,
  )

  return {
    /**
     * EVERY property the designer touched, as one change.
     *
     * `declarations` is the shape a DevTools capture already uses, and the backend already
     * iterates it (`extension_marks.change_lines`) tolerating both spellings — so a mark
     * with three properties renders three lines in the ticket and the PR body with no
     * server change at all.
     *
     * The flat `property`/`from`/`to` fields stay, set from the FIRST changed declaration.
     * They are what every existing reader looks at, and dropping them to make room for the
     * list would quietly blank the summary line on marks that used to have one.
     */
    read() {
      // The decision lives in `styleDeclarations` so it can be tested without a
      // renderer — this function's only job is to describe what the designer touched.
      return declarationsFrom(
        [...state.edits.values()].map((e) => {
          const property = e.option.property
          const view: EditView = {
            property,
            from: display(e.original, property),
            to: display(e.current, property),
            delta: Number((e.current[0] - e.original[0]).toFixed(3)),
          }
          if (e.option.sides !== undefined) view.side = e.side
          return view
        }),
        [...manual],
      )
    },
    isChanged: () =>
      manual.size > 0 ||
      [...state.edits.values()].some(
        (e) => display(e.current, e.option.property) !== display(e.original, e.option.property),
      ),
    focus() {
      stepper.querySelector<HTMLElement>('.stepper__btn:last-of-type')?.focus()
    },
  }
}
