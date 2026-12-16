import type { ReactNode } from 'react'
import { useMemo } from 'react'
import { Select as ChakraSelect, Portal, chakra, createListCollection, useSlotRecipe } from '@chakra-ui/react'
import type { SystemStyleObject } from '@chakra-ui/react'
import { useModalPortalContainer } from './Modal'
import { useFieldControl } from './Field'

/** One row. `subtext` is a ReactNode, not a string, so the CALLER decides whether
 *  it reads as data (model ids in mono) or as prose — the component should not
 *  guess that. */
export interface OptionSelectItem {
  value: string
  label: string
  subtext?: ReactNode
  /** Leading marker beside the label (a vendor dot, an icon). A recognition aid —
   *  never the only thing distinguishing two rows. */
  media?: ReactNode
  /** Trailing status, e.g. a "No key" badge. */
  endLabel?: ReactNode
  disabled?: boolean
  /** REQUIRED when `disabled` — enforced by the union below, not by convention.
   *  A row you cannot choose and are not told why is a dead end, and this control
   *  exists precisely to disclose things. */
  disabledReason?: string
  /** Optional group heading; rows sharing a value are rendered under one label. */
  group?: string
}

type Item =
  | (OptionSelectItem & { disabled?: false })
  | (OptionSelectItem & { disabled: true; disabledReason: string })

export interface OptionSelectProps {
  items: Item[]
  value?: string
  onValueChange?: (value: string) => void
  placeholder?: string
  /** Repeat the chosen row's subtext on the trigger. Default true — the whole
   *  point is that the choice stays legible after it is made. */
  showSubtextInTrigger?: boolean
  size?: 'sm' | 'md'
  invalid?: boolean
  disabled?: boolean
  /** Accessible name when the control is not wrapped in a <Field>. */
  'aria-label'?: string
  /** Open the list exactly as wide as the trigger: for a full-width form field, where a list
   *  narrower than the box it drops from reads as belonging to something else. */
  matchWidth?: boolean
}

interface Slots {
  trigger: SystemStyleObject
  valueText: SystemStyleObject
  triggerSubtext: SystemStyleObject
  indicator: SystemStyleObject
  content: SystemStyleObject
  item: SystemStyleObject
  itemBody: SystemStyleObject
  itemLabel: SystemStyleObject
  itemSubtext: SystemStyleObject
  itemReason: SystemStyleObject
  itemEnd: SystemStyleObject
  group: SystemStyleObject
}

/**
 * A select whose options carry a label AND a subtext.
 *
 * NOT a variant of `Select`: that one is a native <select>, and a browser renders
 * <option> as plain OS text, so a second line is impossible there. Use `Select`
 * for plain value lists — it is smaller and gets keyboard behaviour from the
 * platform for free. Use this when the option needs to explain itself.
 *
 * NOT `Menu` either: a menu item is a COMMAND, an option is a VALUE with a
 * selected state, and screen readers are told the difference. What IS borrowed
 * from Menu is its portal handling — inside a modal the content portals into
 * Dialog.Content, which is overflow:hidden, so an absolutely-positioned popover
 * gets clipped. The first caller of this component lives in the Create Project
 * modal, so that fix ships with it rather than being discovered there.
 */
export function OptionSelect({
  items, value, onValueChange, placeholder = 'Choose one',
  showSubtextInTrigger = true, size = 'md', invalid, disabled,
  'aria-label': ariaLabel, matchWidth,
}: OptionSelectProps) {
  const recipe = useSlotRecipe({ key: 'uiOptionSelect' })
  const styles = recipe({ size }) as unknown as Slots
  const field = useFieldControl()
  const container = useModalPortalContainer()

  const collection = useMemo(
    () => createListCollection({
      items,
      itemToValue: (i) => i.value,
      itemToString: (i) => i.label,
      isItemDisabled: (i) => !!i.disabled,
    }),
    [items],
  )

  const selected = items.find((i) => i.value === value)

  // Render groups in the order they first appear, so the caller controls order
  // by array order alone and never needs a separate sort key.
  const groups = useMemo(() => {
    const out: { name?: string; rows: Item[] }[] = []
    for (const it of items) {
      const last = out[out.length - 1]
      if (last && last.name === it.group) last.rows.push(it)
      else out.push({ name: it.group, rows: [it] })
    }
    return out
  }, [items])

  return (
    <ChakraSelect.Root
      collection={collection}
      // The row matched, not the value's truthiness: '' is a real choice ("None", "Default"), and
      // a value no row carries is no choice at all.
      value={selected ? [selected.value] : []}
      onValueChange={(d) => onValueChange?.(d.value[0])}
      disabled={disabled}
      invalid={invalid}
      positioning={container || matchWidth
        ? { ...(container ? { strategy: 'fixed' as const } : {}), ...(matchWidth ? { sameWidth: true } : {}) }
        : undefined}
      {...field}
    >
      {/* NO `Select.HiddenSelect`. Chakra ships a visually-hidden real `<select>` so the
          control can take part in native form submission — nothing here submits a form
          natively, every screen posts JSON from React state, so it would buy nothing and
          leave the one native `<select>` in the tree, which this system does not use.
          What a reader operates is the button and the listbox below. */}
      <ChakraSelect.Control>
        <ChakraSelect.Trigger css={styles.trigger} aria-label={ariaLabel}>
          <chakra.span minW="0" flex="1">
            <ChakraSelect.ValueText placeholder={placeholder} css={styles.valueText}>
              {selected ? (
                <>
                  {selected.media}
                  {selected.label}
                </>
              ) : null}
            </ChakraSelect.ValueText>
            {showSubtextInTrigger && selected?.subtext ? (
              <chakra.span css={styles.triggerSubtext} display="block">
                {selected.subtext}
              </chakra.span>
            ) : null}
          </chakra.span>
          <ChakraSelect.Indicator css={styles.indicator} />
        </ChakraSelect.Trigger>
      </ChakraSelect.Control>
      {/* null outside a modal → Portal falls back to document.body, unchanged. */}
      <Portal container={container ?? undefined}>
        <ChakraSelect.Positioner>
          <ChakraSelect.Content css={styles.content}>
            {groups.map((g, gi) => (
              <ChakraSelect.ItemGroup key={g.name ?? `g${gi}`}>
                {g.name ? (
                  <ChakraSelect.ItemGroupLabel css={styles.group}>
                    {g.name}
                  </ChakraSelect.ItemGroupLabel>
                ) : null}
                {g.rows.map((it) => (
                  <ChakraSelect.Item key={it.value} item={it} css={styles.item}>
                    <chakra.span css={styles.itemBody}>
                      <chakra.span css={styles.itemLabel}>
                        {it.media}
                        {it.label}
                      </chakra.span>
                      {it.subtext ? (
                        <chakra.span css={styles.itemSubtext} display="block">{it.subtext}</chakra.span>
                      ) : null}
                    </chakra.span>
                    {it.endLabel ? (
                      <chakra.span css={styles.itemEnd}>{it.endLabel}</chakra.span>
                    ) : (
                      <ChakraSelect.ItemIndicator />
                    )}
                    {it.disabled && it.disabledReason ? (
                      <chakra.span css={styles.itemReason}>{it.disabledReason}</chakra.span>
                    ) : null}
                  </ChakraSelect.Item>
                ))}
              </ChakraSelect.ItemGroup>
            ))}
          </ChakraSelect.Content>
        </ChakraSelect.Positioner>
      </Portal>
    </ChakraSelect.Root>
  )
}
