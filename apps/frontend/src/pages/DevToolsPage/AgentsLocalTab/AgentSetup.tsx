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

/** `building`: the composer is a workstream's chat, which shows no agent to name. */
export const setupBlocker = (s: Setup | null, building = false) => {
  const to = building ? 'to keep building' : 'to message this agent'
  return !s ? '' : s.kind === 'choose' ? (building ? `Pick a provider ${to}` : 'Pick a provider for this agent to message it') : s.kind === 'login'
    ? (s.server ? `Connect your server on the Models page ${to}` : `Sign in to ${s.provider} ${to}`)
    : `Install the ${ENGINE[s.harness]} ${to}`
}

function Notice({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return <Flex role="note" gap="10px" mx="8px" p="10px 12px" bg="warning.subtle" borderWidth="1px" borderColor="warning.solid/30" borderRadius="10px">
    <Box color="warning.solid" pt="2px" flexShrink={0}>{icon}</Box>
    <Flex direction="column" gap="8px" minW="0" flex="1" fontSize="12.5px" lineHeight="1.45">
      <Text fontWeight={600} color="warning.solid">{title}</Text>
      {children}
    </Flex>
  </Flex>
}

interface AgentSetupProps { agent: LocalAgent; setup: Setup; checked: string; onCheck: () => void }

/** Why this agent can't run yet, with its fix (R614). Switching to another provider is the model picker above it. */
export function AgentSetup({ agent, setup, checked, onCheck }: AgentSetupProps) {
  const scope = agentScope(agent)
  const connect = useConnectProvider({
    projectId: 'project_id' in scope ? scope.project_id : null,
    workspaceId: 'workspace_id' in scope ? scope.workspace_id : null,
    onProviders: onCheck,
  })
  const where = agent.project_id !== null ? 'project' : 'workspace'
  if (setup.kind === 'login' && setup.server) return <Notice icon={<Lock size={14} />} title={`This ${where} has no server connected`}>
    <Text>This agent runs on your own server, so it can’t run yet. Connect it and pass Test server once, and every agent in this {where} can use it. Or pick a model this {where} is signed in to.</Text>
    <Box><Button size="sm" onClick={() => void connect.connect('endpoint')}>Connect your server</Button></Box>
    {connect.dialog}
  </Notice>
  if (setup.kind === 'choose') return <Notice icon={<Lock size={14} />} title="This agent has no model chosen">
    <Text>The default model here is on a provider this agent won’t follow by itself, so it can’t run yet. Pick the model it runs on above.</Text>
  </Notice>
  if (setup.kind === 'login') return <Notice icon={<Lock size={14} />} title={`This ${where} has no ${setup.provider.replace(/^an? /, '')} login`}>
    <Text>Agents bill every turn to their {where}’s login, so this one can’t run yet. Sign in once and every agent in this {where} can use it. Or pick a model this {where} is signed in to.</Text>
    <Box><Button size="sm" onClick={() => void (agent.provider ? connect.connect(agent.provider) : connect.connectAny())}>Connect {setup.provider}</Button></Box>
    {connect.dialog}
  </Notice>
  const command = INSTALL[setup.harness]
  return <Notice icon={<Terminal size={14} />} title={`The ${ENGINE[setup.harness]} isn’t installed`}>
    <Text>{VENDOR[setup.harness]} run on the {ENGINE[setup.harness]} on this computer. varic looked on your PATH and didn’t find it. Install it in a terminal, then check again.</Text>
    <Flex gap="6px" align="stretch">
      <Box flex="1" minW="0" px="8px" py="5px" bg="bg.canvas" borderWidth="1px" borderColor="border.default" borderRadius="6px"
        fontFamily="mono" fontSize="12px" overflowX="auto" whiteSpace="nowrap">{command}</Box>
      <CopyButton text={command} variant="outline" />
    </Flex>
    <Flex gap="8px" align="center" wrap="wrap">
      <Button size="sm" onClick={onCheck}><RefreshCw size={13} />Check again</Button>
      {checked && <Text color="fg.muted">Last checked {checked}</Text>}
    </Flex>
  </Notice>
}
