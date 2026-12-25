// A select that takes SEVERAL values: the trigger names what is chosen, the list ticks and
// unticks, and nothing leaves the keyboard behaviour of the two single-value selects beside
// it (`OptionSelect`, `SearchSelect`).
//
// WHY NOT `react-select`. It would be a new dependency with its
// own styling engine, re-skinned part by part to reach this system's tokens and dark mode,
// and it would be the one control on the page whose keyboard behaviour differs from every
// other select. The machine under `OptionSelect` already does multiple selection with one
// flag, so this is a sibling rather than a second way of doing the same thing.
//
// IT BORROWS `OptionSelect`'s RECIPE, deliberately. Same trigger, same list, same rows: a
// second recipe would be two files drifting apart over a difference nobody asked for. What
// is genuinely different is only what the TRIGGER says — a value, or several.
//
// THE CHIPS ARE SIBLINGS OF THE TRIGGER, NOT ITS CHILDREN. Each one carries its own remove
// control, and a button inside a button is invalid markup that screen readers and keyboards
// disagree about. So the bordered box is `Select.Control` — a div — holding the chips and
// then the trigger, which takes the rest of the width so the empty space still opens the
// list. The cross appears on hover and whenever the chip has keyboard focus: hover-only
// would put it out of reach of everyone not using a mouse.
//
// TYPEAHEAD, NOT A SEARCH BOX. The platform jumps to a row as you type its first letters,
// which is what a select is expected to do; a filter field inside the list is a different
// control (`SearchSelect`'s job) and would need its own focus contract.
import { useMemo, useRef } from 'react'
import type { ReactNode } from 'react'
import {
  Select as ChakraSelect,
  Portal,
  chakra,
  createListCollection,
  useSlotRecipe,
} from '@chakra-ui/react'
import type { SystemStyleObject } from '@chakra-ui/react'
import { Check, X } from '../icons'
import { useModalPortalContainer } from './Modal'
import { useFieldControl } from './Field'

export interface MultiSelectItem {
  value: string
  label: string
  /** The second line on the row — an address, an owner, a reason. */
  subtext?: ReactNode
  /** Leading marker (a vendor mark, an icon). A recognition aid, never the only thing
   *  telling two rows apart. */
  media?: ReactNode
  disabled?: boolean
  /** Drawn back, because the thing this row names is switched off somewhere else. It is
   *  still choosable: the caller decides what an off-but-chosen row means. */
  dimmed?: boolean
  /** Chosen, and not this reader's to unchoose: its chip has no remove control and no
   *  change of the selection, by pointer or key, drops it. */
  locked?: boolean
}

export interface MultiSelectProps {
  items: MultiSelectItem[]
  /** The chosen values. Controlled — this component holds no selection of its own. */
  value: string[]
  onValueChange: (values: string[]) => void
  /** Shown when nothing is chosen. Say what to do ("Choose sources"), not what it is. */
  placeholder?: string
  /** How many chips are drawn before the rest collapse into "+N". */
  maxChips?: number
  /** How tall the list may get before it scrolls. A cap is not optional: a project with
   *  thirty connections would otherwise draw a list taller than the panel holding it. */
  maxListHeight?: string
  /** How wide the list may get. It is anchored on the TRIGGER, which is only the strip of
   *  the field the chips left over, so without a floor the rows wrap a word at a time. */
  minListWidth?: string
  size?: 'sm' | 'md'
  invalid?: boolean
  disabled?: boolean
  /** Accessible name when the control is not wrapped in a `<Field>`. */
  'aria-label'?: string
}

interface Slots {
  trigger: SystemStyleObject
  valueText: SystemStyleObject
  indicator: SystemStyleObject
  content: SystemStyleObject
  item: SystemStyleObject
  itemBody: SystemStyleObject
  itemLabel: SystemStyleObject
  itemSubtext: SystemStyleObject
}

export function MultiSelect({
  items, value, onValueChange, placeholder = 'Choose', maxChips = 3,
  maxListHeight = '240px', minListWidth = '240px', size = 'md', invalid, disabled,
  'aria-label': ariaLabel,
}: MultiSelectProps) {
  const recipe = useSlotRecipe({ key: 'uiOptionSelect' })
  const styles = recipe({ size }) as unknown as Slots
  const field = useFieldControl()
  const container = useModalPortalContainer()
  const triggerRef = useRef<HTMLButtonElement>(null)

  const collection = useMemo(
    () => createListCollection({
      items,
      itemToValue: i => i.value,
      itemToString: i => i.label,
      isItemDisabled: i => !!i.disabled,
    }),
    [items],
  )

  // IN THE LIST'S ORDER, not the order they were ticked: the trigger and the list read the
  // same way, so finding what is chosen never means scanning twice.
  const chosen = items.filter(i => value.includes(i.value))
  const held = chosen.filter(i => i.locked).map(i => i.value)
  const change = (next: string[]) => onValueChange([...next, ...held.filter(v => !next.includes(v))])
  const chips = chosen.slice(0, maxChips)
  const extra = chosen.length - chips.length

  return (
    <ChakraSelect.Root
      multiple
      collection={collection}
      value={value}
      onValueChange={d => change(d.value)}
      disabled={disabled}
      invalid={invalid}
      positioning={container ? { strategy: 'fixed' } : undefined}
      {...field}
    >
      {/* NO `Select.HiddenSelect`. Chakra ships a visually-hidden real `<select>` so the
          control can take part in native form submission — nothing here submits a form
          natively, every screen posts JSON from React state, so it would buy nothing and
          leave the one native `<select>` in the tree, which this system does not use.
          What a reader operates is the button and the listbox below. */}
      {/* ONE BOX, DRAWN ONCE. The bordered field is `Select.Control` (a div). The trigger
          is a transparent button filling it, so a press anywhere opens the list; the chips
          sit above that surface with their own buttons, which is why they can carry a
          remove control at all — a button inside a button is markup no screen reader
          agrees about. Two bordered boxes was the first attempt and it read as two fields.
          Focus is drawn on the BOX, since the button it belongs to is invisible. */}
      <ChakraSelect.Control
        css={{
          ...styles.trigger,
          position: 'relative',
          display: 'flex',
          alignItems: 'center',
          // EVERY ONE OF THESE OVERRIDES SOMETHING THE TRIGGER RECIPE SET. It was written
          // for one value and an indicator at the far end, so it carries
          // `justify-content: space-between` — which pushed the chips to opposite ends of
          // the field with a lake between them. Chips pack from the left.
          justifyContent: 'flex-start',
          flexWrap: 'wrap',
          gap: '6px',
          paddingRight: '30px',
          cursor: disabled ? 'not-allowed' : 'pointer',
          '&:has(button[data-part="trigger"]:focus-visible)': {
            outline: '2px solid',
            outlineColor: 'focusRing',
            outlineOffset: '2px',
          },
        }}
      >
        {chosen.length === 0 ? (
          <chakra.span css={styles.valueText} pointerEvents="none">{placeholder}</chakra.span>
        ) : null}

        {chips.map(c => (
          <chakra.span
            key={c.value}
            data-chip=""
            onClick={() => triggerRef.current?.click()}
            position="relative"
            zIndex="1"
            display="inline-flex"
            alignItems="center"
            gap="2px"
            flexShrink="0"
            maxW="100%"
            pl="7px"
            pr="2px"
            py="1px"
            borderRadius="5px"
            bg="bg.subtle"
            border="1px solid"
            borderColor="border.subtle"
            fontSize="12px"
            color="fg.default"
            opacity={c.dimmed ? 0.55 : undefined}
            css={{ '&:hover [data-chip-remove], & [data-chip-remove]:focus-visible': { opacity: 1 } }}
          >
            {c.media}
            {/* Explicit, not the `truncate` shorthand: inside a flex chip that one takes
                the whole max-width and the chip renders with a lake of empty space. */}
            <chakra.span
              overflow="hidden"
              textOverflow="ellipsis"
              whiteSpace="nowrap"
              maxW="130px"
            >
              {c.label}
            </chakra.span>
            {c.locked ? <chakra.span w="5px" /> : <chakra.button
              type="button"
              data-chip-remove=""
              aria-label={`Remove ${c.label}`}
              disabled={disabled}
              onClick={(e: { stopPropagation: () => void }) => {
                e.stopPropagation()
                change(value.filter(v => v !== c.value))
              }}
              display="inline-flex"
              alignItems="center"
              justifyContent="center"
              w="16px"
              h="16px"
              ml="1px"
              borderRadius="3px"
              color="fg.muted"
              opacity={0}
              transition="opacity 80ms"
              _hover={{ bg: 'bg.hover', color: 'fg.default' }}
            >
              <X size={11} />
            </chakra.button>}
          </chakra.span>
        ))}
        {extra > 0 ? (
          <chakra.span position="relative" fontSize="12px" color="fg.muted" flexShrink="0" pointerEvents="none">
            +{extra}
          </chakra.span>
        ) : null}

        {/* OVER THE WHOLE FIELD, so the list is anchored on the field and not on whatever
            strip the chips left over — anchored on the strip, the rows wrapped a word at a
            time. Invisible, because the box under it is what a reader sees; it still holds
            the accessible name and value, and the focus ring is drawn on the box. */}
        <ChakraSelect.Trigger
          ref={triggerRef}
          aria-label={ariaLabel}
          css={{
            // `&&` DOUBLES THE SPECIFICITY on purpose: the trigger carries the theme's own
            // select styling, and a plain override wins or loses depending on which class
            // the sheet emits last. Losing means the field draws twice.
            '&&': {
              position: 'absolute',
              inset: 0,
              width: '100%',
              height: '100%',
              opacity: 0,
              border: 'none',
              background: 'transparent',
              boxShadow: 'none',
              padding: 0,
              minHeight: 'auto',
              cursor: 'inherit',
            },
          }}
        >
          <ChakraSelect.ValueText placeholder={placeholder} />
        </ChakraSelect.Trigger>

        <ChakraSelect.Indicator
          css={{
            ...styles.indicator,
            position: 'absolute',
            right: '10px',
            top: '50%',
            transform: 'translateY(-50%)',
            pointerEvents: 'none',
          }}
        />
      </ChakraSelect.Control>
      {/* null outside a modal → Portal falls back to document.body, unchanged. */}
      <Portal container={container ?? undefined}>
        <ChakraSelect.Positioner>
          <ChakraSelect.Content
            css={{
              ...styles.content,
              maxHeight: maxListHeight,
              minWidth: minListWidth,
              width: 'max-content',
              maxWidth: 'min(360px, calc(100vw - 32px))',
            }}
          >
            {items.map(item => (
              <ChakraSelect.Item
                key={item.value}
                item={item}
                css={styles.item}
                opacity={item.dimmed ? 0.55 : undefined}
              >
                <chakra.span css={styles.itemBody} display="flex" alignItems="center" gap="8px">
                  {item.media}
                  <chakra.span minW="0">
                    <chakra.span css={styles.itemLabel} display="block">{item.label}</chakra.span>
                    {item.subtext ? (
                      <chakra.span css={styles.itemSubtext} display="block">{item.subtext}</chakra.span>
                    ) : null}
                  </chakra.span>
                </chakra.span>
                {/* THE TICK IS DRAWN, not implied: `ItemIndicator` renders whatever it is
                    given and nothing by default, so without this a reader opening the list
                    cannot tell which rows are already chosen. */}
                <ChakraSelect.ItemIndicator>
                  <chakra.span display="inline-flex" color="accent.solid" flexShrink="0">
                    <Check size={14} />
                  </chakra.span>
                </ChakraSelect.ItemIndicator>
              </ChakraSelect.Item>
            ))}
          </ChakraSelect.Content>
        </ChakraSelect.Positioner>
      </Portal>
    </ChakraSelect.Root>
  )
}
