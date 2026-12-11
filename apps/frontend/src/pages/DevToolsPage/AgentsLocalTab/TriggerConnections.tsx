// Agents › Connections: read-only. Each Slack kind's status, and the one way to change it —
// Integrations › Slack, where Slack is managed.
import { Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { useNavigate } from 'react-router-dom'
import type { SlackScope } from '../../../services/agentsTriggerService'
import { KINDS, OPEN_NOTE, integrationsPath, readOnlyLine } from '../../../components/SlackConnect/model'
import { KindIcon, SlackBadge } from '../../../components/SlackConnect/parts'
import { useSlackKinds } from '../../../components/SlackConnect/useSlack'

export function TriggerConnections({ scope }: { scope: SlackScope }) {
  const navigate = useNavigate()
  const k = useSlackKinds(scope)
  const any = k.shown.some(x => { const s = k.statusOf(x.kind); return s !== 'unread' && !!s?.connected })
  return <Flex direction="column" gap="16px" px="32px" py="20px" maxW="720px">
    <Box><Text as="h1" textStyle="h1">Connections</Text>
      <Text fontSize="13.5px" color="fg.muted" mt="4px">Mention the Varic bot in Slack to start an agent. Slack is set up in Integrations.</Text></Box>
    <Box as="section" aria-labelledby="agents-slack" borderWidth="1px" borderColor="border.default" borderRadius="10px" overflow="hidden">
      <Flex align="center" gap="12px" px="16px" py="14px">
        <VendorMark id="slack" tone={any ? 'brand' : 'muted'} />
        <Box flex="1" minW="0"><Text as="h2" id="agents-slack" textStyle="h4">Slack</Text>
          <Text textStyle="caption" color="fg.muted">{k.shown.length > 1 ? 'Cloud agents and This computer agents each use their own connection.' : KINDS[k.shown[0].kind].usedBy}</Text></Box>
        <Button size="sm" variant={any ? 'outline' : 'solid'} onClick={() => navigate(integrationsPath(k.shown.find(x => x.manage)!.kind))}>
          Manage in Integrations</Button>
      </Flex>
      {/* Slack's two connections, inset under it: one Slack holding two, never three peers. */}
      <Box as="ul" aria-label="Slack connections" listStyleType="none" m="0" mx="16px" mb="16px" p="0"
        bg="bg.subtle" borderWidth="1px" borderColor="border.subtle" borderRadius="8px">
      {k.shown.map(({ kind }, i) => {
        const s = k.statusOf(kind)
        const known = s === 'unread' ? null : s
        return <Flex as="li" key={kind} align="flex-start" gap="10px" px="14px" py="12px" borderTopWidth={i ? '1px' : '0'} borderColor="border.subtle">
          <Box mt="2px" color="fg.muted"><KindIcon kind={kind} /></Box>
          <Box flex="1" minW="0">
            <Text fontWeight={600} fontSize="13.5px">{KINDS[kind].name}</Text>
            <Text fontSize="13px" color="fg.muted">{s !== 'unread' ? readOnlyLine(kind, known) : kind === 'computer' ? 'Managed in the Varic desktop app' : 'Couldn’t read it from here'}</Text>
            {known?.connected && !known.listening && <Text fontSize="12px" color="danger.solid" mt="2px">{known.reason}</Text>}
            {kind === 'computer' && <Text fontSize="12px" color="fg.muted" mt="2px">{OPEN_NOTE}</Text>}
          </Box>
          {known?.connected ? <SlackBadge status={known} />
            : <Button variant="link" size="sm" onClick={() => navigate(integrationsPath(kind))}>Connect in Integrations</Button>}
        </Flex>
      })}
      </Box>
    </Box>
    {k.error && <Text role="alert" color="danger.solid">{k.error}</Text>}
    <Text textStyle="caption" color="fg.muted">Read-only here. Connect, reconnect and disconnect live in Integrations › Slack.</Text>
  </Flex>
}
