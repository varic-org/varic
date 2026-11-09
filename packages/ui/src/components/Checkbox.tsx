import { forwardRef } from 'react'
import type { ReactNode } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

export interface CheckboxProps
  extends Omit<HTMLChakraProps<'label'>, 'onChange'> {
  checked?: boolean
  onChange?: (checked: boolean) => void
  disabled?: boolean
  label?: ReactNode
  children?: ReactNode
}

export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(
  function Checkbox({ checked, onChange, disabled, label, children, ...rest }, ref) {
    const content = label ?? children
    return (
      <chakra.label
        display="flex"
        alignItems="flex-start"
        gap="8px"
        // A control's own label is primary text. Set on the ROOT rather than the span
        // below so rich children inherit it too — the span only wraps STRING children,
        // so a label built from elements was picking up whatever the page happened to
        // inherit, and every caller was compensating with an explicit colour.
        color="fg.default"
        cursor={disabled ? 'not-allowed' : 'pointer'}
        opacity={disabled ? 0.6 : 1}
        // The ring belongs to the WHOLE row, not to the 13px native box, so a keyboard
        // user can see which label they are on. It lives here rather than in each caller.
        // `_focusVisible` would never fire: a label is not focusable, so the state to
        // match is its INPUT's, which is what `:has` reads.
        css={{ '&:has(input:focus-visible)': { boxShadow: 'focus' } }}
        {...rest}
      >
        <chakra.input
          ref={ref}
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange?.(e.target.checked)}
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
