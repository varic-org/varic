import { defineTokens } from '@chakra-ui/react'

// controls = md(6), cards+modals = lg(10), badges = full
export const radii = defineTokens.radii({
  none: { value: '0' },
  sm: { value: '4px' },
  md: { value: '6px' },
  lg: { value: '10px' },
  xl: { value: '14px' },
  full: { value: '9999px' },
})
