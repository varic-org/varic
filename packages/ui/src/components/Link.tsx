import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

export interface LinkProps extends HTMLChakraProps<'a'> {}

export const Link = forwardRef<HTMLAnchorElement, LinkProps>(
  function Link({ color, ...rest }, ref) {
    return (
      <chakra.a
        ref={ref}
        color={color ?? 'accent.solid'}
        cursor="pointer"
        textDecoration="none"
        _hover={{ textDecoration: 'underline' }}
        _focusVisible={{
          outline: '2px solid',
          outlineColor: 'focusRing',
          outlineOffset: '2px',
        }}
        {...rest}
      />
    )
  },
)
