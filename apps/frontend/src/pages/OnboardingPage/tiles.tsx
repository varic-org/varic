// The fork tiles and the domain-suggestion card — presentational, no state of their own.
import type { ReactNode } from 'react'
import { Box, Button, Code, Flex, Label, Span, Text } from '@varic/ui'
import type { WorkspaceHit } from './helpers'

interface ChoiceTileProps {
  icon: ReactNode
  title: string
  body: string
  onClick: () => void
}

/**
 * A selection tile that is a real button. Everything inside is a <span> on purpose — a
 * <div>/<p> inside <button> is outside the button content model, and Chakra's Flex/Text
 * would hand us both.
 */
function ChoiceTile({ icon, title, body, onClick }: ChoiceTileProps) {
  return (
    <Button
      variant="outline" onClick={onClick} flex="1" height="auto" minH="auto"
      px="16px" py="14px" borderRadius="10px" gap="6px" textAlign="left" whiteSpace="normal"
      display="flex" flexDirection="column" alignItems="flex-start" justifyContent="flex-start"
    >
      <Span display="inline-flex" alignItems="center" gap="8px" color="accent.solid">
        {icon}
        <Span textStyle="body" fontWeight={600} color="fg.default">{title}</Span>
      </Span>
      <Span textStyle="bodySmall" fontWeight={400} color="fg.muted">{body}</Span>
    </Button>
  )
}

/** Name over `varic.ai/<slug>` + bucketed count. Shared by the suggestion and search rows. */
function WorkspaceIdentity({ name, bucket, slug }: { name: string; bucket: string; slug: string }) {
  return (
    <Box minW="0">
      <Text textStyle="bodySmall" fontWeight={600} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
        {name}
      </Text>
      <Flex align="center" gap="6px" mt="2px">
        <Code textStyle="codeSmall" color="fg.muted">varic.ai/{slug}</Code>
        <Text textStyle="caption" color="fg.muted">· {bucket}</Text>
      </Flex>
    </Box>
  )
}

interface SuggestionCardProps {
  rows: WorkspaceHit[]
  busyId: number | null
  onRequest: (row: WorkspaceHit) => void
}

function SuggestionCard({ rows, busyId, onRequest }: SuggestionCardProps) {
  return (
    <Box border="1px solid" borderColor="border.default" borderRadius="10px" bg="bg.subtle" p="14px" mb="18px">
      <Label as="p" mb="2px">Your team is already on varic</Label>
      <Text textStyle="bodySmall" color="fg.muted" mb="10px">
        {rows.length === 1 ? 'One workspace' : `${rows.length} workspaces`} on your email domain. An admin approves
        before you get in.
      </Text>
      <Flex direction="column" gap="8px">
        {rows.map(row => (
          <Flex
            key={row.id} align="center" justify="space-between" gap="10px" px="10px" py="8px"
            bg="bg.surface" border="1px solid" borderColor="border.subtle" borderRadius="6px"
          >
            <WorkspaceIdentity name={row.name} slug={row.slug} bucket={row.member_bucket} />
            <Button
              size="sm" variant="outline" flexShrink={0}
              loading={busyId === row.id} disabled={busyId != null}
              onClick={() => onRequest(row)}
            >
              Request to join
            </Button>
          </Flex>
        ))}
      </Flex>
    </Box>
  )
}

export { ChoiceTile, WorkspaceIdentity, SuggestionCard }
