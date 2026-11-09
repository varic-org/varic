import { Box, Button, Flex, Input, Text } from '@varic/ui'
import { Check } from '@varic/ui/icons'
import { onBox } from '../../../../services/agentsLocalService'
import type { TemplateCreated } from '../../../../services/agentsLocalTypes'
import { CopyButton } from '../CopyButton'
import { webhookReach } from '../WebhookFields'

export function CreatedNotice({ made, setup, onOpen }: { made: TemplateCreated; setup: string; onOpen: () => void }) {
  const hooks = made.triggers.filter(t => t.url)
  return <Flex direction="column" gap="16px" maxW="640px" w="100%" mx="auto" p="48px 32px">
    <Flex align="center" gap="10px" color="accent.solid"><Check size={20} aria-hidden />
      <Text as="h1" fontSize="20px" fontWeight={600} color="fg.default">{made.agent.name} is ready</Text></Flex>
    {hooks.map(t => <Box key={t.id} p="16px" borderWidth="1px" borderColor="border.default" borderRadius="14px">
      <Text fontSize="14px" fontWeight={500}>Webhook URL</Text>
      <Flex gap="8px" mt="8px"><Input readOnly value={t.url} fontFamily="mono" fontSize="12.5px" aria-label="Webhook URL" />
        <CopyButton text={t.url ?? ''} variant="outline" /></Flex>
      <Text fontSize="12.5px" color="warning.solid" mt="6px">Shown once — copy it now. Anyone with it can start this agent.</Text>
      {setup && <Text fontSize="12.5px" color="fg.muted" mt="10px">{setup}</Text>}
      <Text fontSize="12.5px" color="fg.muted" mt="6px">{webhookReach(onBox())}</Text>
    </Box>)}
    <Box><Button onClick={onOpen}>Open {made.agent.name}</Button></Box>
  </Flex>
}
