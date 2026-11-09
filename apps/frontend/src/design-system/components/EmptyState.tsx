import type { ReactNode } from 'react'
import { Flex, Box, Text } from '@varic/ui'

interface EmptyStateProps {
  /** A lucide icon (or any node). Rendered in fg.muted. */
  icon?: ReactNode
  title: string
  description?: string
  /** Optional primary action, e.g. a <Button>. */
  action?: ReactNode
  /** Tighter vertical rhythm for small areas like a board column. */
  compact?: boolean
}

/**
 * One consistent empty-state treatment across the app — icon + title +
 * optional description + optional action, centered. Replaces the ~11
 * bare-<Text> "nothing here yet" one-liners that each looked different.
 */
export function EmptyState({ icon, title, description, action, compact }: EmptyStateProps) {
  return (
    <Flex
      direction="column"
      align="center"
      justify="center"
      textAlign="center"
      minH={compact ? '120px' : '260px'}
      gap="8px"
      px="20px"
    >
      {icon && <Box color="fg.muted" lineHeight="0" mb="2px">{icon}</Box>}
      <Text textStyle="bodySmall" fontWeight={600} color="fg.default">{title}</Text>
      {description && (
        <Text textStyle="bodySmall" color="fg.muted" maxW="320px">{description}</Text>
      )}
      {action && <Box mt="6px">{action}</Box>}
    </Flex>
  )
}
