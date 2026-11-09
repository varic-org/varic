import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

const LEVEL_STYLE = { 1: 'h1', 2: 'h2', 3: 'h3', 4: 'h4' } as const
const LEVEL_TAG = { 1: 'h1', 2: 'h2', 3: 'h3', 4: 'h4' } as const

export interface HeadingProps extends HTMLChakraProps<'h2'> {
  level?: 1 | 2 | 3 | 4
}

export const Heading = forwardRef<HTMLHeadingElement, HeadingProps>(
  function Heading({ level = 2, textStyle, color, ...rest }, ref) {
    return (
      <chakra.h2
        as={LEVEL_TAG[level]}
        ref={ref}
        textStyle={textStyle ?? LEVEL_STYLE[level]}
        color={color ?? 'fg.default'}
        {...rest}
      />
    )
  },
)
