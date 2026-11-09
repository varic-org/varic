import { Flex, Text, Span, colors } from '../../../design-system'

export function RunStatusBanner({ inProgressCount, queuedCount }: { inProgressCount: number; queuedCount: number }) {
  if (inProgressCount === 0 && queuedCount === 0) return null

  const parts: string[] = []
  if (inProgressCount > 0) {
    parts.push(`${inProgressCount} run${inProgressCount === 1 ? '' : 's'} in progress`)
  }
  if (queuedCount > 0) {
    parts.push(`${queuedCount} queued`)
  }

  return (
    <Flex
      align="center"
      gap="6px"
      px="12px"
      py="5px"
      bg={colors.inProgressBg}
      borderBottom={`1px solid ${colors.inProgressText}33`}
      flexShrink={0}
    >
      <svg width="10" height="10" viewBox="0 0 14 14" fill={colors.inProgressText}>
        <polygon points="3,2 11,7 3,12" />
      </svg>
      <Text
        fontFamily="body"
        fontSize="11px"
        color={colors.inProgressText}
      >
        {parts.join(' · ')}
        {inProgressCount > 0 && (
          <Span color={colors.muted} ml="6px">
            — your next run will queue automatically
          </Span>
        )}
      </Text>
    </Flex>
  )
}
