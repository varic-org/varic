// The trigger form's line: which Slack connection this agent's trigger uses, and the way to
// Integrations, with that kind open, when it is not there or not listening.
import { Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { CircleAlert } from '@varic/ui/icons'
import { useNavigate } from 'react-router-dom'
import type { SlackConnection, SlackKind } from '../../services/agentsTriggerTypes'
import { integrationsPath, triggerUse } from './model'

const TONE = { ok: 'success.solid', warn: 'warning.solid', bad: 'danger.solid' } as const

export function TriggerSlackUse({ kind, status }: { kind: SlackKind; status: SlackConnection | null }) {
  const navigate = useNavigate()
  const u = triggerUse(kind, status)
  return <Flex role="status" align="flex-start" gap="10px" p="10px 12px" borderRadius="10px" borderWidth="1px" borderColor="border.default"
    bg={u.tone === 'ok' ? undefined : u.tone === 'warn' ? 'warning.subtle' : 'danger.subtle'}>
    <Box mt="2px" color={TONE[u.tone]}>{u.tone === 'ok' ? <VendorMark id="slack" tone="brand" /> : <CircleAlert size={16} />}</Box>
    <Box flex="1" minW="0">
      <Text fontWeight={600} fontSize="13.5px">{u.title}</Text>
      <Text fontSize="12.5px" color="fg.muted">{u.sub}</Text>
      {u.link && <Button variant="link" size="sm" onClick={() => navigate(integrationsPath(kind))}>{u.link}</Button>}
    </Box>
  </Flex>
}
