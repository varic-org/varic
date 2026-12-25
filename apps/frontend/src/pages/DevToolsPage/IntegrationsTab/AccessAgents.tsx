// The agents a limited connection is given to, under the people in "Who can use this". A
// compact field, not a second list: people stay the dialog's focus. Words and order: access.ts.
import { Box, Button, Field, Flex, MultiSelect, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { COPY } from './access'
import type { AgentItem } from './access'

interface AccessAgentsProps {
  name: string
  items: AgentItem[]
  picked: number[]
  loading: boolean
  failed: boolean
  disabled: boolean
  onPick: (ids: number[]) => void
  onRetry: () => void
}

const LABEL = { textStyle: 'caption', fontWeight: 600, color: 'fg.default' } as const

export function AccessAgents({ name, items, picked, loading, failed, disabled, onPick, onRetry }: AccessAgentsProps) {
  const any = picked.length > 0
  if (!loading && !failed && items.length === 0) {
    return (
      <Box mt="16px">
        <Text {...LABEL} mb="6px">{COPY.agents}</Text>
        <Text textStyle="caption" color="fg.muted">{COPY.noAgents}</Text>
      </Box>
    )
  }
  const help = (
    <Flex as="span" gap="6px" mt="2px">
      {any && (
        <Box as="span" color="warning.solid" lineHeight="0" mt="2px" flexShrink={0} aria-hidden="true">
          <TriangleAlert size={14} />
        </Box>
      )}
      <Text as="span" textStyle="caption" color={any ? 'fg.default' : 'fg.muted'}>{COPY.agentsHelp(name)}</Text>
    </Flex>
  )
  return (
    <Box mt="16px">
      <Field label={<Text as="span" {...LABEL}>{COPY.agents}</Text>} helperText={help}>
        <MultiSelect size="sm" aria-label={COPY.agents} placeholder={loading ? COPY.agentsLoading : COPY.pickAgents} maxChips={3}
          maxListHeight="220px" items={items} value={picked.map(String)} disabled={loading || disabled}
          onValueChange={values => onPick(values.map(Number))} />
      </Field>
      {failed && (
        <Flex align="center" gap="8px" mt="8px">
          <Text textStyle="caption" color="fg.muted">{COPY.agentsFailed}</Text>
          <Button variant="link" size="sm" onClick={onRetry}>{COPY.retry}</Button>
        </Flex>
      )}
    </Box>
  )
}
