import type { ReactNode } from 'react'
import { Box, Text } from '@varic/ui'

/**
 * Shared inline error banner. One consistent treatment for surfaced failures
 * (load errors, failed saves) across the app — semantic danger tokens, so it
 * flips in dark mode, and role="alert" so assistive tech announces it.
 */
export function ErrorText({ children }: { children: ReactNode }) {
  return (
    <Box
      role="alert"
      px="12px"
      py="9px"
      borderRadius="8px"
      bg="danger.subtle"
      border="1px solid"
      borderColor="danger.solid"
    >
      <Text textStyle="bodySmall" color="danger.solid">{children}</Text>
    </Box>
  )
}
