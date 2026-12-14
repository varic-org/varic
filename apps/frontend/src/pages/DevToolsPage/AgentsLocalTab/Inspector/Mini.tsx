// The capabilities pane collapsed: a thin strip with what starts it, what it may touch and its
// model, each one click from opening the pane again.
import type { ReactNode } from 'react'
import { Box, Button, Flex } from '@varic/ui'
import { Shield, Zap } from '@varic/ui/icons'
import type { LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { modelIdLabel } from '../../../../components/ModelPicker/gateway'
import { permissionLabel } from '../agentOptions'
import { startsLine } from './summary'

interface MiniProps {
  agent: LocalAgent
  triggers: AgentTrigger[]
  bot: string
  ready: boolean
  onOpen: () => void
}

function Tile({ label, icon, children, onOpen }: { label: string; icon: ReactNode; children: ReactNode; onOpen: () => void }) {
  return <Button variant="ghost" w="44px" h="auto" py="8px" px="0" borderRadius="8px" display="flex" flexDirection="column" alignItems="center" gap="4px"
    color="fg.muted" fontSize="10px" fontWeight={600} aria-label={label} title={label} onClick={onOpen}>{icon}<Box as="span" maxW="40px" truncate>{children}</Box></Button>
}

export function Mini({ agent, triggers, bot, ready, onOpen }: MiniProps) {
  const on = triggers.filter(t => t.enabled).length + (agent.proactive ? 1 : 0)
  const access = permissionLabel(agent.tools)
  const model = agent.model ? modelIdLabel(agent.model, agent.provider) : ''
  const first = model.split(/[\s-]+/).find(w => w.toLowerCase() !== 'claude') ?? model
  const word = first.charAt(0).toUpperCase() + first.slice(1)
  return <Flex as="aside" aria-label="Capabilities, collapsed" direction="column" align="center" gap="6px" pt="12px">
    <Tile label={startsLine(agent, triggers, bot)} icon={<Zap size={16} />} onOpen={onOpen}>{on} on</Tile>
    <Tile label={access} icon={<Shield size={16} />} onOpen={onOpen}>{access === 'Read only' ? 'Read' : 'Write'}</Tile>
    <Tile label={model || 'No model chosen yet'} onOpen={onOpen}
      icon={<Box w="8px" h="8px" my="4px" borderRadius="full" bg={model && ready ? 'success.solid' : 'warning.solid'} aria-hidden />}>{word || 'Model'}</Tile>
  </Flex>
}
