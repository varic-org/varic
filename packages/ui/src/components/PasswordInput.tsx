import { forwardRef, useState } from 'react'
import { chakra } from '@chakra-ui/react'
import { Input } from './Input'
import type { InputProps } from './Input'
import { Button } from './Button'

// type=password Input, full width, with its Show/Hide toggle inside the field at the right.
// Wrap in a <Field> for label/helper/error.
export interface PasswordInputProps extends Omit<InputProps, 'type'> {
  toggleLabel?: string
}

export const PasswordInput = forwardRef<HTMLInputElement, PasswordInputProps>(
  function PasswordInput({ toggleLabel = 'value', disabled, value, ...rest }, ref) {
    const [visible, setVisible] = useState(false)
    return (
      <chakra.div position="relative" w="100%">
        <Input
          ref={ref}
          type={visible ? 'text' : 'password'}
          value={value}
          disabled={disabled}
          autoComplete="off"
          spellCheck={false}
          fontFamily="mono"
          w="100%"
          pr="64px"
          {...rest}
        />
        <Button
          variant="ghost"
          size="sm"
          position="absolute"
          right="4px"
          top="50%"
          transform="translateY(-50%)"
          h="28px"
          px="10px"
          disabled={disabled || !value}
          aria-pressed={visible}
          aria-label={visible ? `Hide ${toggleLabel}` : `Show ${toggleLabel}`}
          onClick={() => setVisible((v) => !v)}
          color="accent.solid"
          whiteSpace="nowrap"
        >
          {visible ? 'Hide' : 'Show'}
        </Button>
      </chakra.div>
    )
  },
)
