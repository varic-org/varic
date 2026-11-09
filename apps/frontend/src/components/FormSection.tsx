import type { ReactNode } from 'react'
import { Box, Flex, Grid, Text } from '@varic/ui'

interface SectionProps {
  title: string
  description: ReactNode
  children: ReactNode
  // First section in a step body skips the top divider; later ones draw one.
  first?: boolean
}

// Left context column (title + one-line description) beside a full-width stacked
// field column. Collapses to a single column on narrow viewports.
export function Section({ title, description, children, first }: SectionProps) {
  return (
    <Grid
      gridTemplateColumns={{ base: '1fr', md: '186px 1fr' }}
      gap={{ base: '10px', md: '28px' }}
      pt={first ? '0' : '22px'}
      mt={first ? '0' : '22px'}
      borderTop={first ? undefined : '1px solid'}
      borderColor={first ? undefined : 'border.subtle'}
    >
      <Box>
        <Text fontSize="14px" fontWeight="600" color="fg.default" mb="4px">
          {title}
        </Text>
        <Text textStyle="caption" color="fg.muted" lineHeight="1.5">
          {description}
        </Text>
      </Box>
      <Flex direction="column" gap="16px" minW="0">
        {children}
      </Flex>
    </Grid>
  )
}
