import type { KeyboardEvent, ReactNode } from 'react'
import { forwardRef, useRef } from 'react'
import { chakra, useSlotRecipe } from '@chakra-ui/react'
import type { HTMLChakraProps, SystemStyleObject } from '@chakra-ui/react'

export interface ChoiceCardItem {
  value: string
  title: ReactNode
  /** The line under the title: what picking it means. */
  description?: ReactNode
}

export interface ChoiceCardsProps extends Omit<HTMLChakraProps<'div'>, 'onChange' | 'columns'> {
  value: string
  onChange: (value: string) => void
  items: ChoiceCardItem[]
  /** Accessible name of the group. */
  'aria-label': string
  /** A fixed column count; omitted, the cards wrap at `minCardWidth`. */
  columns?: number
  minCardWidth?: string
  disabled?: boolean
}

interface Slots {
  root: SystemStyleObject
  card: SystemStyleObject
  title: SystemStyleObject
  description: SystemStyleObject
}

/**
 * One choice among a few, each a card that says what it means — a radiogroup to assistive
 * tech, with arrow keys moving the choice and a single tab stop (SegmentedControl's roving
 * focus). Use SegmentedControl when a word per option is enough, OptionSelect when the list
 * is long. Nothing is checked until the caller says so.
 */
export const ChoiceCards = forwardRef<HTMLDivElement, ChoiceCardsProps>(
  function ChoiceCards({ value, onChange, items, columns, minCardWidth = '150px', disabled = false, ...rest }, ref) {
    const recipe = useSlotRecipe({ key: 'uiChoiceCards' })
    const styles = recipe() as unknown as Slots
    const els = useRef<(HTMLButtonElement | null)[]>([])
    const checked = items.findIndex(i => i.value === value)
    const tabStop = checked === -1 ? 0 : checked

    const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
      if (disabled || !items.length) return
      const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
      if (!step) return
      e.preventDefault()
      const next = (tabStop + step + items.length) % items.length
      onChange(items[next].value)
      els.current[next]?.focus()
    }

    return (
      <chakra.div
        ref={ref}
        role="radiogroup"
        aria-disabled={disabled || undefined}
        css={styles.root}
        gridTemplateColumns={columns ? `repeat(${columns}, minmax(0, 1fr))` : `repeat(auto-fit, minmax(${minCardWidth}, 1fr))`}
        onKeyDown={onKeyDown}
        {...rest}
      >
        {items.map((item, i) => (
          <chakra.button
            key={item.value}
            ref={(el: HTMLButtonElement | null) => { els.current[i] = el }}
            type="button"
            role="radio"
            aria-checked={i === checked}
            disabled={disabled}
            tabIndex={i === tabStop ? 0 : -1}
            css={styles.card}
            onClick={() => onChange(item.value)}
          >
            <chakra.span css={styles.title}>{item.title}</chakra.span>
            {item.description ? <chakra.span css={styles.description}>{item.description}</chakra.span> : null}
          </chakra.button>
        ))}
      </chakra.div>
    )
  },
)
