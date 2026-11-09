import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

export type SkeletonProps = HTMLChakraProps<'div'>

/**
 * A loading placeholder. Size it with `height`/`width`; everything else is token-driven.
 *
 * `pulse` is not a name we define — Chakra emits its default `@keyframes pulse` into
 * `@layer base` from the provider, so referencing it by bare name is enough.
 */
export const Skeleton = forwardRef<HTMLDivElement, SkeletonProps>(function Skeleton(props, ref) {
  return (
    <chakra.div
      ref={ref}
      bg="bg.hover"
      borderRadius="sm"
      height="1em"
      animation="pulse 1.4s ease-in-out infinite"
      css={{ '@media (prefers-reduced-motion: reduce)': { animation: 'none' } }}
      {...props}
    />
  )
})
