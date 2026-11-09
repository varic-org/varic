import { forwardRef } from 'react'
import type { ReactNode } from 'react'
import { chakra, useSlotRecipe } from '@chakra-ui/react'
import type { HTMLChakraProps, SystemStyleObject } from '@chakra-ui/react'

/** A boolean control. The API deliberately mirrors Checkbox so the two read as
    siblings at the call site (`checked` + `onChange(next)`, not a details object).
    The label renders BEFORE the control and the root is the <label>, so
    `<Switch>{rowContent}</Switch>` makes the whole row the hit target — which is
    how the model picker's Thinking row toggles from anywhere on the row. */
export interface SwitchProps extends Omit<HTMLChakraProps<'label'>, 'onChange'> {
  checked?: boolean
  onChange?: (checked: boolean) => void
  disabled?: boolean
  children?: ReactNode
}

interface Slots {
  root: SystemStyleObject
  input: SystemStyleObject
  label: SystemStyleObject
  control: SystemStyleObject
  thumb: SystemStyleObject
}

export const Switch = forwardRef<HTMLInputElement, SwitchProps>(
  function Switch({ checked, onChange, disabled, children, 'aria-label': ariaLabel, ...rest }, ref) {
    const recipe = useSlotRecipe({ key: 'uiSwitch' })
    const styles = recipe({}) as unknown as Slots
    // `data-checked` is an EMPTY string when on and absent when off, because that
    // is precisely what Chakra's `_checked` condition matches ([data-checked]).
    const on = checked ? '' : undefined

    return (
      <chakra.label css={styles.root} data-disabled={disabled ? '' : undefined} {...rest}>
        {/* aria-label names the INPUT, not the <label>: a switch with no children (a row's
            label sits beside it) otherwise reads as an unnamed switch. */}
        {/* The input IS the control: Space toggles it, the wrapping <label> makes the
            whole row a hit target, and role="switch" on a checkbox gets aria-checked
            from the input's own checked state — no ARIA to keep in sync by hand. The
            track and thumb below are decoration, driven by data-checked, so THIS file
            owns the geometry instead of layering ours on top of Chakra's. */}
        <chakra.input
          ref={ref}
          className="peer"
          type="checkbox"
          role="switch"
          aria-label={ariaLabel}
          checked={!!checked}
          disabled={disabled}
          onChange={(e) => onChange?.(e.target.checked)}
          css={styles.input}
        />
        {children ? <chakra.span css={styles.label}>{children}</chakra.span> : null}
        <chakra.span css={styles.control} data-checked={on} aria-hidden="true">
          <chakra.span css={styles.thumb} data-checked={on} />
        </chakra.span>
      </chakra.label>
    )
  },
)
