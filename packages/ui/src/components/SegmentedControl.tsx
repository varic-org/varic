import type { KeyboardEvent, ReactNode } from 'react'
import { forwardRef, useRef } from 'react'
import { chakra, useSlotRecipe } from '@chakra-ui/react'
import type { HTMLChakraProps, SystemStyleObject } from '@chakra-ui/react'

export interface SegmentedControlItem {
  value: string
  label: ReactNode
  icon?: ReactNode
}

export interface SegmentedControlProps extends Omit<HTMLChakraProps<'div'>, 'onChange'> {
  value: string
  onChange: (value: string) => void
  items: SegmentedControlItem[]
  size?: 'sm' | 'md'
  /** 'tabs' (default) switches between views; 'radio' picks a mode or setting, which is a
   *  radiogroup to assistive tech, not a tablist. */
  semantics?: 'tabs' | 'radio'
  disabled?: boolean
}

interface Slots {
  root: SystemStyleObject
  item: SystemStyleObject
  icon: SystemStyleObject
}

export const SegmentedControl = forwardRef<HTMLDivElement, SegmentedControlProps>(
  function SegmentedControl(
    { value, onChange, items, size = 'md', semantics = 'tabs', disabled = false, ...rest },
    ref
  ) {
    const recipe = useSlotRecipe({ key: 'segmentedControl' })
    const styles = recipe({ size }) as unknown as Slots
    const itemEls = useRef<(HTMLButtonElement | null)[]>([])

    const selectedIndex = items.findIndex((item) => item.value === value)
    // Roving tabindex: the selected segment is the tab stop (first item if none match).
    const tabStop = selectedIndex === -1 ? 0 : selectedIndex

    const radio = semantics === 'radio'

    const handleKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
      if (disabled) return
      let next = -1
      if (e.key === 'ArrowRight') next = (selectedIndex + 1) % items.length
      else if (e.key === 'ArrowLeft') next = (selectedIndex - 1 + items.length) % items.length
      else if (e.key === 'Home') next = 0
      else if (e.key === 'End') next = items.length - 1
      if (next === -1) return
      e.preventDefault()
      if (next === selectedIndex) return
      onChange(items[next].value)
      itemEls.current[next]?.focus()
    }

    return (
      <chakra.div
        ref={ref}
        role={radio ? 'radiogroup' : 'tablist'}
        aria-disabled={disabled || undefined}
        css={styles.root}
        onKeyDown={handleKeyDown}
        {...rest}
      >
        {items.map((item, i) => (
          <chakra.button
            key={item.value}
            ref={(el: HTMLButtonElement | null) => {
              itemEls.current[i] = el
            }}
            type="button"
            role={radio ? 'radio' : 'tab'}
            aria-selected={radio ? undefined : i === selectedIndex}
            aria-checked={radio ? i === selectedIndex : undefined}
            disabled={disabled}
            tabIndex={i === tabStop ? 0 : -1}
            css={styles.item}
            onClick={() => onChange(item.value)}
          >
            {item.icon ? <chakra.span css={styles.icon}>{item.icon}</chakra.span> : null}
            {item.label}
          </chakra.button>
        ))}
      </chakra.div>
    )
  }
)
