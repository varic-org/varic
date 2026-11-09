import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

export interface TextProps extends HTMLChakraProps<'p'> {}

export const Text = forwardRef<HTMLParagraphElement, TextProps>(
  function Text({ textStyle, color, ...rest }, ref) {
    return (
      <chakra.p
        ref={ref}
        textStyle={textStyle ?? 'body'}
        color={color ?? 'fg.default'}
        {...rest}
      />
    )
  },
)
