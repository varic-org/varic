import { useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import type { AgentStep, AgentTurn, LocalAgent } from '../../../services/agentsLocalTypes'
import { ModelPicker } from '../../../components/ModelPicker'
import { useAgentModelPicker } from './agentModels'
import { payloadText } from './turnPresentation'
import { agentScope } from './agentScope'
import { CopyButton } from './CopyButton'

interface TurnFailureProps { agent: LocalAgent; turn: AgentTurn; steps: AgentStep[]; onRetry: () => Promise<unknown> | void
  onRetryWith: (model: string) => Promise<unknown> | void; superseded?: boolean }

export function TurnFailure({ agent, turn, steps, onRetry, onRetryWith, superseded }: TurnFailureProps) {
  const [choose, setChoose] = useState(false)
  const [model, setModel] = useState(turn.settings?.model ?? agent.model)
  // A retry starts a run: its buttons wait while it is asked, so a second click starts no second one.
  const [asking, setAsking] = useState(false)
  const ask = (retry: () => Promise<unknown> | void) => { setAsking(true); void Promise.resolve(retry()).finally(() => setAsking(false)) }
  const retryModel = () => ask(async () => { await onRetryWith(model); setChoose(false) })
  const picker = useAgentModelPicker({ scope: agentScope(agent), projectId: agent.project_id, workspaceId: agent.workspace_id ?? null, lockProvider: true,
    enabled: choose && !superseded, value: { provider: agent.provider, model, effort: '' }, onChange: p => setModel(p.model) })
  const log = steps.filter(s => s.kind === 'error').map(s => payloadText(s.payload)).join('\n') || turn.error
  const tools = turn.settings?.tools ?? agent.tools
  const edits = tools.includes('write') || tools.includes('edit')
  return <Flex direction="column" gap="10px" maxW="920px" p="14px 16px" bg="bg.canvas" borderWidth="1px" borderColor="danger.solid/30" borderRadius="10px">
    <Box><Text fontSize="14.5px" fontWeight={600}>The task stopped with an error</Text>
      <Text fontSize="13.5px" color="fg.muted">{turn.error || 'The engine could not finish this task.'}{edits ? '' : ' Nothing in your folder was changed — this agent can’t edit files.'}</Text></Box>
    {log && log !== turn.error && <Box as="pre" m="0" p="10px 12px" bg="bg.subtle" borderWidth="1px" borderColor="border.default" borderRadius="8px" fontFamily="mono"
      fontSize="12.5px" lineHeight="1.55" whiteSpace="pre-wrap" overflowWrap="anywhere" maxH="200px" overflowY="auto">{log}</Box>}
    <Flex gap="8px" wrap="wrap" align="center">
      {!superseded && <><Button size="sm" disabled={asking} onClick={() => ask(onRetry)}>Retry</Button>
        <Button size="sm" variant="ghost" onClick={() => setChoose(!choose)} aria-expanded={choose}>Try another model</Button></>}
      <CopyButton text={log} label="Copy full log" />
    </Flex>
    {choose && !superseded && <Flex gap="8px" align="center"><Box flex="1">
      <ModelPicker {...picker} /></Box>
      <Button size="sm" disabled={asking} onClick={retryModel}>Retry with this model</Button></Flex>}
  </Flex>
}
