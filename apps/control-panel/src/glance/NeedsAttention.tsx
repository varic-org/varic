import { Box, Flex, Text } from '@varic/ui'
import { colors } from '../design-system'
import type { AttentionItem } from '@varic/shared'
import { statusVisual, type StatusKey } from './status'
import StatusBadge from './StatusBadge'

const HARD = new Set(['failed', 'stale', 'over_capacity'])

function severityToStatusKey(a: AttentionItem): StatusKey {
  switch (a.severity) {
    case 'failed': return a.can_retry ? 'retrying' : 'failed'
    case 'stale': return 'stale'
    case 'over_capacity': return 'failed'
    case 'waiting': return 'waiting'
    case 'starting': return 'starting'
    case 'stood_down': return 'stood_down'
  }
}

function AttentionRow({ a }: { a: AttentionItem }) {
  const key = severityToStatusKey(a)
  const v = statusVisual(key)
  const hard = HARD.has(a.severity)
  const errorLine = a.last_error ? a.last_error.split('\n')[0] : ''

  return (
    <Box
      bg={colors.cardBg}
      borderLeft="3px solid"
      borderLeftColor={v.color}
      border="1px solid"
      borderColor={colors.border}
      borderRadius="7px"
      px="14px"
      py="11px"
      mb="8px"
    >
      <Flex align="center" gap="12px" justify="space-between">
        <Flex align="center" gap="10px" minW={0}>
          <Text as="span" fontSize="10px" color={v.color} flexShrink={0}>
            {v.glyph}
          </Text>
          <Text textStyle="h2" fontSize="13px" fontWeight={600} color={colors.text}>
            {a.project_name}
          </Text>
          <Text textStyle="body" fontSize="12px" color={colors.muted}>
            {a.client}
          </Text>
        </Flex>
        <Flex align="center" gap="12px" flexShrink={0}>
          <StatusBadge statusKey={key} label={a.status_label} />
        </Flex>
      </Flex>
      <Text
        textStyle={hard ? 'code' : 'body'}
        fontSize="12px"
        color={hard ? colors.riskOff : colors.warn}
        mt="6px"
        title={a.last_error || a.reason}
        overflow="hidden"
        textOverflow="ellipsis"
        whiteSpace="nowrap"
      >
        {errorLine || a.reason}
      </Text>
    </Box>
  )
}

export default function NeedsAttention({
  items,
  emptyText = 'All runners healthy and fresh.',
}: {
  items: AttentionItem[]
  emptyText?: string
}) {
  if (items.length === 0) {
    return (
      <Box py="10px" mb="24px">
        <Text as="span" textStyle="body" fontSize="13px" fontWeight={500} color={colors.accent}>
          ✓ Nothing needs attention.{' '}
        </Text>
        <Text as="span" textStyle="body" fontSize="13px" color={colors.muted}>
          {emptyText}
        </Text>
      </Box>
    )
  }

  const anyHard = items.some((i) => HARD.has(i.severity))
  const titleColor = anyHard ? colors.riskOff : colors.warn

  return (
    <Box mb="24px">
      <Text
        textStyle="h2"
        fontSize="12px"
        fontWeight={700}
        letterSpacing="0.5px"
        color={titleColor}
        mb="8px"
      >
        NEEDS ATTENTION ({items.length})
      </Text>
      {items.map((a) => (
        <AttentionRow key={a.id} a={a} />
      ))}
    </Box>
  )
}
