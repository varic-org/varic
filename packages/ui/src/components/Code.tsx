import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

export interface CodeProps extends HTMLChakraProps<'code'> {
  variant?: 'plain' | 'subtle'
}

export const Code = forwardRef<HTMLElement, CodeProps>(
  function Code({ textStyle, variant = 'plain', color, ...rest }, ref) {
    const subtle =
      variant === 'subtle'
        ? { bg: 'bg.subtle', px: '1', py: '0.5', borderRadius: 'sm' }
        : {}
    return (
      <chakra.code
        ref={ref}
        textStyle={textStyle ?? 'code'}
        color={color ?? 'fg.default'}
        {...subtle}
        {...rest}
      />
    )
  },
)
