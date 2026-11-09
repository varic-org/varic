import { forwardRef } from 'react'
import type { ReactNode } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

export interface RadioProps
  extends Omit<HTMLChakraProps<'label'>, 'onChange'> {
  /** Radios sharing a `name` are ONE group: exactly one checked, arrow keys move
      between them. Callers rendering a group across several containers must pass
      the same name to all of them or the browser treats each container as its
      own group and lets two rows read as checked. */
  name: string
  value?: string
  checked?: boolean
  onChange?: (checked: boolean) => void
  disabled?: boolean
  label?: ReactNode
  children?: ReactNode
}

/** The Checkbox's twin — same label/gap/disabled treatment, native input so
    grouping, arrow-key roving and the checked announcement come from the
    platform rather than from hand-rolled ARIA. */
export const Radio = forwardRef<HTMLInputElement, RadioProps>(
  function Radio({
    name, value, checked, onChange, disabled, label, children,
    // The naming props ride the INPUT, not this wrapper. A radio with no visible
    // label text gets its whole accessible name from here, and aria-label on the
    // <label> element names nothing — the control would announce as an unnamed
    // radio button. Verified in the browser gate, which asserts the input itself
    // carries the name.
    'aria-label': ariaLabel,
    'aria-labelledby': ariaLabelledBy,
    'aria-describedby': ariaDescribedBy,
    ...rest
  }: RadioProps, ref) {
    const content = label ?? children
    return (
      <chakra.label
        display="flex"
        alignItems="flex-start"
        gap="8px"
        color="fg.default"
        cursor={disabled ? 'not-allowed' : 'pointer'}
        opacity={disabled ? 0.6 : 1}
        {...rest}
      >
        <chakra.input
          ref={ref}
          type="radio"
          name={name}
          value={value}
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange?.(e.target.checked)}
          aria-label={ariaLabel}
          aria-labelledby={ariaLabelledBy}
          aria-describedby={ariaDescribedBy}
          mt="3px"
          cursor="inherit"
          css={{ accentColor: 'accent.solid' }}
        />
        {typeof content === 'string' ? (
          <chakra.span textStyle="bodySmall">{content}</chakra.span>
        ) : (
          content
        )}
      </chakra.label>
    )
  },
)
