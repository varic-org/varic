import { onBox } from '../../../services/agentsLocalService'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Lock, RefreshCw, Terminal } from '@varic/ui/icons'
import type { AgentProvider, AgentsHealth, LocalAgent } from '../../../services/agentsLocalTypes'
import { CopyButton } from './CopyButton'
import { agentScope } from './agentScope'
import { useConnectProvider } from '../../../components/ConnectProvider'
import { providerLabel } from '../../../providers/registry'

const INSTALL = { claude: 'npm install -g @anthropic-ai/claude-code', codex: 'npm install -g @openai/codex', pi: 'npm install -g @earendil-works/pi-coding-agent' }
const ENGINE = { claude: 'claude CLI', codex: 'codex CLI', pi: 'Pi engine' }
const VENDOR = { claude: 'Anthropic agents', codex: 'OpenAI agents', pi: 'These agents' }

// `server`: the agent runs on the project's own server, which is connected on the Models page, not signed in to.
// `choose`: logins exist, but the agent names no provider and the default is none it can follow.
export type Setup = { kind: 'login'; provider: string; server?: boolean } | { kind: 'choose' } | { kind: 'engine'; harness: AgentProvider['harness'] }

export function setupNeeded(agent: LocalAgent, providers: AgentProvider[] | null, health: AgentsHealth | null): Setup | null {
  if (!providers) return null
  // No provider: the default's login, never the first one listed (R636).
  const chosen = providers.find(p => (agent.provider ? p.id === agent.provider : p.default))
  if (!chosen && !agent.provider && providers.length) return { kind: 'choose' }
  if (!chosen) return agent.provider === 'endpoint'
    ? { kind: 'login', provider: 'your server', server: true }
    : { kind: 'login', provider: agent.provider ? providerLabel(agent.provider) : 'an AI provider' }
  if (onBox()) return null
  return health?.harnesses?.[chosen.harness]?.installed === false ? { kind: 'engine', harness: chosen.harness } : null
}

export const setupBlocker = (s: Setup | null) =>
  !s ? '' : s.kind === 'choose' ? 'Pick a provider for this agent to message it' : s.kind === 'login'
    ? (s.server ? 'Connect your server on the Models page to message this agent' : `Sign in to ${s.provider} to message this agent`)
    : `Install the ${ENGINE[s.harness]} to message this agent`

function Notice({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return <Flex gap="14px" maxW="720px" p="20px 22px" bg="bg.subtle" borderWidth="1px" borderColor="warning.solid/30" borderRadius="12px">
    <Flex align="center" justify="center" w="36px" h="36px" flexShrink={0} borderRadius="9px" bg="warning.subtle" color="warning.solid">{icon}</Flex>
    <Flex direction="column" gap="10px" minW="0" flex="1">
      <Text fontSize="16px" fontWeight={600}>{title}</Text>
      {children}
    </Flex>
  </Flex>
}

interface AgentSetupProps { agent: LocalAgent; setup: Setup; checked: string; onEdit: () => void; onCheck: () => void }

export function AgentSetup({ agent, setup, checked, onEdit, onCheck }: AgentSetupProps) {
  const scope = agentScope(agent)
  const connect = useConnectProvider({
    projectId: 'project_id' in scope ? scope.project_id : null,
    workspaceId: 'workspace_id' in scope ? scope.workspace_id : null,
    onProviders: onCheck,
  })
  const where = agent.project_id !== null ? 'project' : 'workspace'
  if (setup.kind === 'login' && setup.server) return <Notice icon={<Lock size={16} />} title={`This ${where} has no server connected`}>
    <Text color="fg.muted" fontSize="14px">This agent runs on your own server, so it can’t run yet. Connect it and pass Test server once, and every agent in this {where} can use it.</Text>
    <Flex gap="8px" wrap="wrap">
      <Button onClick={() => void connect.connect('endpoint')}>Connect your server</Button>
    </Flex>
    <Text fontSize="12.5px" color="fg.muted">Or switch this agent to a provider this {where} is already signed in to, in{' '}
      <Button variant="link" size="sm" fontSize="12.5px" textDecoration="underline" onClick={onEdit}>Edit</Button>.</Text>
    {connect.dialog}
  </Notice>
  if (setup.kind === 'choose') return <Notice icon={<Lock size={16} />} title="This agent has no provider chosen">
    <Text color="fg.muted" fontSize="14px">The default model here is on a provider this agent won’t follow by itself, so it can’t run yet. Pick the provider this agent runs on.</Text>
    <Flex gap="8px" wrap="wrap">
      <Button onClick={onEdit}>Pick a provider</Button>
    </Flex>
  </Notice>
  if (setup.kind === 'login') return <Notice icon={<Lock size={16} />} title={`This ${where} has no ${setup.provider.replace(/^an? /, '')} login`}>
    <Text color="fg.muted" fontSize="14px">Agents bill every turn to their {where}’s login, so this one can’t run yet. Sign in once and every agent in this {where} can use it.</Text>
    <Flex gap="8px" wrap="wrap">
      <Button onClick={() => void (agent.provider ? connect.connect(agent.provider) : connect.connectAny())}>Connect {setup.provider}</Button>
    </Flex>
    {connect.dialog}
    <Text fontSize="12.5px" color="fg.muted">Or switch this agent to a provider this {where} is already signed in to, in{' '}
      <Button variant="link" size="sm" fontSize="12.5px" textDecoration="underline" onClick={onEdit}>Edit</Button>.</Text>
  </Notice>
  const command = INSTALL[setup.harness]
  return <Notice icon={<Terminal size={16} />} title={`The ${ENGINE[setup.harness]} isn’t installed`}>
    <Text color="fg.muted" fontSize="14px">{VENDOR[setup.harness]} run on the {ENGINE[setup.harness]} on this computer. varic looked on your PATH and didn’t find it. Install it in a terminal, then check again.</Text>
    <Flex gap="8px" align="stretch">
      <Box flex="1" minW="0" px="12px" py="9px" bg="bg.hover" borderWidth="1px" borderColor="border.default" borderRadius="8px"
        fontFamily="mono" fontSize="13px" overflowX="auto" whiteSpace="nowrap">{command}</Box>
      <CopyButton text={command} variant="outline" />
    </Flex>
    <Flex gap="8px" align="center" wrap="wrap">
      <Button onClick={onCheck}><RefreshCw size={14} />Check again</Button>
      <Button variant="outline" onClick={onEdit}>Switch provider</Button>
      {checked && <Text fontSize="12.5px" color="fg.muted">Last checked {checked}</Text>}
    </Flex>
  </Notice>
}
