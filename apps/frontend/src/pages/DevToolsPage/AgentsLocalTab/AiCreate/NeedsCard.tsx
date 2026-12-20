// What the agent needs that is not connected yet, each with its Connect, and Check again.
import { Box, Button, Flex, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import type { AgentScope } from '../../../../services/agentsLocalTypes'
import type { DraftNeed } from '../../../../services/agentsDraftService'
import type { Runs } from '../agentScope'
import { useNeedFix } from '../TemplateGallery/Needs'

const NOOP = () => {}

interface NeedsCardProps {
  needs: DraftNeed[]
  scope: AgentScope
  runs: Runs
  disabled: boolean
  /** What the last check found, when nothing changed. */
  note: string
  onCheck: () => void
}

export function NeedsCard({ needs, scope, runs, disabled, note, onCheck }: NeedsCardProps) {
  // A connect dialog closing checks again; the provider dialog's own reads would check on every open.
  const { run, dialog } = useNeedFix({ scope, runs, onRecheck: NOOP, onConnected: onCheck })
  return <Box borderWidth="1px" borderColor="warning.solid/30" borderRadius="12px" overflow="hidden" bg="bg.canvas">
    <Text as="h4" px="14px" pt="12px" pb="6px" fontSize="13.5px" fontWeight={600}>To do this, connect</Text>
    {needs.map(n => <Flex key={`${n.kind}:${n.label}`} data-need={n.kind} align="center" gap="10px" px="14px" py="10px" borderTopWidth="1px" borderColor="border.subtle">
      <Box color="warning.solid" flexShrink={0}><TriangleAlert size={15} aria-hidden /></Box>
      <Box flex="1" minW="0">
        <Text fontSize="13.5px" fontWeight={500}>{n.label}</Text>
        {n.why && <Text fontSize="12.5px" color="fg.muted" lineHeight="1.45">{n.why}</Text>}
      </Box>
      <Button size="sm" variant="outline" flexShrink={0} onClick={() => run[n.kind](n.label)}>Connect</Button>
    </Flex>)}
    <Flex align="center" gap="8px" px="14px" py="8px" borderTopWidth="1px" borderColor="border.subtle">
      <Button size="sm" variant="ghost" disabled={disabled} onClick={onCheck}>Check again</Button>
      <Text role="status" fontSize="12.5px" color="fg.muted">{note}</Text>
    </Flex>
    {dialog}
  </Box>
}
