import type { ReactNode } from 'react'
import { useMemo, useRef, useState } from 'react'
import {
  Combobox, Portal, chakra, createListCollection, useFilter, useSlotRecipe,
} from '@chakra-ui/react'
import type { SystemStyleObject } from '@chakra-ui/react'
import { Check, ChevronDown, X } from '../icons'
import { useModalPortalContainer } from './Modal'
import { useFieldControl } from './Field'
import { shownItems } from './searchSelectItems'

/** One row. Mirrors `OptionSelectItem` so the two composite selects stay swappable —
 *  moving a list from one to the other should not mean rewriting the item shape. */
export interface SearchSelectItem {
  value: string
  label: string
  /** Second line, in the list only. A ReactNode so the CALLER decides whether it reads
   *  as data or as prose. */
  subtext?: ReactNode
  /** Leading marker beside the label (a dot, a small icon). A recognition aid — never
   *  the only thing distinguishing two rows. */
  media?: ReactNode
  /** Trailing note, e.g. `default`. */
  endLabel?: ReactNode
  disabled?: boolean
  /** Optional group heading; consecutive rows sharing a value render under one label. */
  group?: string
}

export interface SearchSelectProps {
  items: SearchSelectItem[]
  value?: string
  onValueChange?: (value: string) => void
  /** Shown when nothing is chosen. Say what to do ("Search branches…"), not what it is. */
  placeholder?: string
  /** Leading icon naming the KIND of value — a branch, a model, a repo. Decorative and
   *  `aria-hidden`; it must never be the only thing telling the two apart. */
  icon?: ReactNode
  size?: 'sm' | 'md'
  /** `mono` for refs, ids and paths, so the field and the list render them alike. */
  face?: 'body' | 'mono'
  /** `tall` opens more of the list at once, for one that is scanned as well as searched. */
  list?: 'regular' | 'tall'
  invalid?: boolean
  disabled?: boolean
  /** Whether a chosen value can be cleared back to none. Off by default: most callers
   *  require a value, and offering an X that leads to an invalid form is a trap. */
  clearable?: boolean
  /** Empty-filter copy. Defaults to a generic line; pass something specific when you can
   *  name what was searched ("No branches match"). */
  emptyText?: string
  /** Offers the typed text as a row of its own, for a value the list does not hold (a new model id). */
  allowCustom?: boolean
  /** Accessible name when the control is not wrapped in a <Field>. */
  'aria-label'?: string
  /** The form-control name of the text input, so two of these in one dialog are distinct. */
  name?: string
  /** Text was typed that matches no option and the field closed, so it was discarded and
   *  the committed choice is shown again. Called with that text — say so beside the field,
   *  or the person believes they chose it. Called with '' once they type or pick again. */
  onUnmatched?: (text: string) => void
}

interface Slots {
  control: SystemStyleObject
  icon: SystemStyleObject
  input: SystemStyleObject
  trigger: SystemStyleObject
  clear: SystemStyleObject
  content: SystemStyleObject
  item: SystemStyleObject
  itemBody: SystemStyleObject
  itemLabel: SystemStyleObject
  itemSubtext: SystemStyleObject
  itemEnd: SystemStyleObject
  group: SystemStyleObject
  empty: SystemStyleObject
}

/**
 * A select you can type into: the input filters the list as you go.
 *
 * Use it when FINDING the value is the hard part — branches, models, projects, repos.
 * For a short closed enum use `Select` (native, smaller, free platform behaviour); when an
 * option needs a second line to explain itself but the list is short, use `OptionSelect`.
 * The dividing line is list length, not preference: a filter box over three options is
 * furniture.
 *
 * Built on Chakra's Combobox (Ark UI), so roving focus, `aria-activedescendant`, the
 * listbox/option roles and the typeahead announcements come from the platform rather than
 * from hand-rolled ARIA. Two things this wrapper adds that the primitive does not give you:
 *
 * * **Filtering is locale-aware** (`useFilter` + `contains`), not `String.includes` — a
 *   branch called `feature/ÜBER` matches `uber`. It matches the value too, so a typed id finds
 *   its row.
 * * **It works inside a modal.** Dialog content is `overflow: hidden`, so an absolutely
 *   positioned popover is clipped; the list portals into the dialog container and switches
 *   to fixed positioning, the same fix `Menu` and `OptionSelect` already carry. The first
 *   caller lives in a modal, so it ships with the component instead of being rediscovered.
 */
// One object for the life of the module: useFilter keys its memo on it.
const FILTER = { sensitivity: 'base' } as const

export function SearchSelect({
  items, value, onValueChange, placeholder = 'Search…', icon,
  size = 'md', face = 'body', list = 'regular', invalid, disabled, clearable = false,
  emptyText = 'Nothing matches that.', allowCustom = false, 'aria-label': ariaLabel, name, onUnmatched,
}: SearchSelectProps) {
  const recipe = useSlotRecipe({ key: 'uiSearchSelect' })
  const styles = recipe({ size, face, list }) as unknown as Slots
  const field = useFieldControl()
  const container = useModalPortalContainer()
  const { contains } = useFilter(FILTER)

  // The input shows the chosen label when closed and the query while filtering. Keeping the
  // query in state (rather than letting the primitive own it) is what allows the field to
  // return to the selected label on close instead of stranding a half-typed filter. The list
  // is derived from the query, so items that arrive or change mid-search stay filtered by it.
  const [query, setQuery] = useState('')
  const [highlighted, setHighlighted] = useState<string | null>(null)
  // The label last PICKED, or null once something else is typed: a pick also closes the
  // field with the query still in it, and that is not a discarded entry.
  const picked = useRef<string | null>(null)
  const collection = useMemo(() => createListCollection<SearchSelectItem>({
    items: shownItems(items, query, contains, allowCustom),
    itemToValue: (i) => i.value,
    itemToString: (i) => i.label,
    isItemDisabled: (i) => !!i.disabled,
  }), [items, query, contains, allowCustom])
  const selectedLabel = items.find((i) => i.value === value)?.label ?? (allowCustom ? value ?? '' : '')

  const groups = useMemo(() => {
    const out: { name?: string; rows: SearchSelectItem[] }[] = []
    for (const it of collection.items) {
      const last = out[out.length - 1]
      if (last && last.name === it.group) last.rows.push(it)
      else out.push({ name: it.group, rows: [it] })
    }
    return out
  }, [collection])

  return (
    <Combobox.Root
      // Chakra's own combobox recipe styles the INPUT as a standalone outline field (border,
      // radius, inset focus ring, 12px inline padding) and positions the indicator group
      // absolutely over a full-width input. This wrapper's control is an inline flex row that
      // owns the box and the ring, so those defaults are not tweaks to override — they are a
      // different layout. `unstyled` drops them and makes uiSearchSelect the only styling.
      unstyled
      collection={collection}
      value={value ? [value] : []}
      inputValue={query}
      onValueChange={(d) => {
        picked.current = collection.items.find((i) => i.value === d.value[0])?.label ?? ''
        onUnmatched?.('')
        onValueChange?.(d.value[0] ?? '')
      }}
      onInputValueChange={(d) => {
        if (d.inputValue && d.inputValue !== picked.current) { picked.current = null; onUnmatched?.('') }
        setQuery(d.inputValue)
      }}
      onHighlightChange={(d) => setHighlighted(d.highlightedValue)}
      onOpenChange={(d) => {
        // Closing discards the query and shows the committed choice again — a field left
        // reading `fea` after the user picked `feat/checkout` would misreport the value.
        if (!d.open) {
          const typed = query.trim()
          if (onUnmatched && typed && picked.current === null && typed !== selectedLabel) {
            // Typed in full and left: that IS a choice. Anything else was not one.
            const exact = items.find((i) => i.label === typed && !i.disabled)
            if (exact) onValueChange?.(exact.value)
            else onUnmatched(typed)
          }
          setQuery('')
        }
      }}
      selectionBehavior="replace"
      disabled={disabled}
      invalid={invalid}
      positioning={container ? { strategy: 'fixed' } : undefined}
      openOnClick
      {...field}
    >
      <Combobox.Control css={styles.control}>
        {icon ? (
          <chakra.span css={styles.icon} aria-hidden="true">{icon}</chakra.span>
        ) : null}
        <Combobox.Input
          css={styles.input}
          placeholder={selectedLabel || placeholder}
          aria-label={ariaLabel}
          name={name}
          // Enter with no row highlighted takes the typed text, when a value outside the list is allowed.
          onKeyDown={(e) => {
            if (e.key === 'Enter' && allowCustom && !highlighted && query.trim()) {
              picked.current = query.trim()
              onValueChange?.(query.trim())
              setQuery('')
            }
          }}
        />
        {clearable && value ? (
          <Combobox.ClearTrigger css={styles.clear} aria-label="Clear selection">
            <X size={14} />
          </Combobox.ClearTrigger>
        ) : null}
        <Combobox.Trigger css={styles.trigger} aria-label="Show options">
          <ChevronDown size={14} />
        </Combobox.Trigger>
      </Combobox.Control>

      {/* null outside a modal → Portal falls back to document.body, unchanged. */}
      <Portal container={container ?? undefined}>
        <Combobox.Positioner>
          <Combobox.Content css={styles.content}>
            <Combobox.Empty css={styles.empty}>{emptyText}</Combobox.Empty>
            {groups.map((g, gi) => (
              <Combobox.ItemGroup key={g.name ?? `g${gi}`}>
                {g.name ? (
                  <Combobox.ItemGroupLabel css={styles.group}>{g.name}</Combobox.ItemGroupLabel>
                ) : null}
                {g.rows.map((it) => (
                  <Combobox.Item key={it.value} item={it} css={styles.item}>
                    <chakra.span css={styles.itemBody}>
                      <Combobox.ItemText css={styles.itemLabel}>
                        {it.media}
                        {it.label}
                      </Combobox.ItemText>
                      {it.subtext ? (
                        <chakra.span css={styles.itemSubtext} display="block">{it.subtext}</chakra.span>
                      ) : null}
                    </chakra.span>
                    {it.endLabel ? (
                      <chakra.span css={styles.itemEnd}>{it.endLabel}</chakra.span>
                    ) : (
                      <Combobox.ItemIndicator><Check size={13} /></Combobox.ItemIndicator>
                    )}
                  </Combobox.Item>
                ))}
              </Combobox.ItemGroup>
            ))}
          </Combobox.Content>
        </Combobox.Positioner>
      </Portal>
    </Combobox.Root>
  )
}
