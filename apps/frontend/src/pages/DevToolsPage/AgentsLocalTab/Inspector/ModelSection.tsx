// The inspector's "Model": the one shared picker (its effort with it), saved as soon as it is
// picked, and whether it can run: each gap names its fix (R614, R621, R740). In a new agent's setup
// it starts on the first model ready here (R621 as amended); an older agent with none says so.
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Check } from '@varic/ui/icons'
import { onBox } from '../../../../services/agentsLocalService'
import type { AgentInput, AgentProvider, AgentsHealth, LocalAgent } from '../../../../services/agentsLocalTypes'
import { ModelPicker } from '../../../../components/ModelPicker'
import { useConnectProvider } from '../../../../components/ConnectProvider'
import { SIGN_IN_CLOUD_NOTE, providerDef, providerLabel } from '../../../../providers/registry'
import { AgentSetup } from '../AgentSetup'
import type { Setup } from '../AgentSetup'
import { ENGINE, UNTESTED } from '../agentOptions'
import { useAgentModelPicker } from '../agentModels'
import type { AgentPick } from '../agentModels'
import { agentScope, providersHref } from '../agentScope'
import { Needs, SMALL, Section } from './parts'

interface ModelSectionProps {
  agent: LocalAgent
  providers: AgentProvider[] | null
  health: AgentsHealth | null
  setup: Setup | null
  checked: string
  onCheck: () => void
  onSave: (patch: Partial<AgentInput>) => Promise<boolean>
  prefill?: boolean
  /** Saves the model `prefill` picked; else `onSave` does. */
  onPrefill?: (pick: AgentPick) => void
}

export function ModelSection({ agent, providers, health, setup, checked, onCheck, onSave, prefill, onPrefill }: ModelSectionProps) {
  const navigate = useNavigate()
  const [reload, setReload] = useState(0)
  const scope = agentScope(agent)
  const noProject = agent.project_id === null
  const where = noProject ? 'workspace' : 'project'
  const cloud = onBox()
  const connect = useConnectProvider({ projectId: agent.project_id, workspaceId: agent.workspace_id ?? null, onProviders: () => { setReload(n => n + 1); onCheck() } })
  const picker = useAgentModelPicker({ scope, projectId: agent.project_id, workspaceId: agent.workspace_id ?? null, disabled: !providers, reload, connect,
    value: { provider: agent.provider, model: agent.model, effort: agent.effort ?? '' }, onChange: p => void onSave(p), onPrefill,
    // A model it can run now: a login here and, on this computer, its CLI installed.
    prefill: prefill ? id => !!providers?.some(p => p.id === id && (cloud || health?.harnesses?.[p.harness]?.installed !== false)) : undefined })
  const provider = providers?.find(p => p.id === agent.provider)
  const installed = cloud || (provider ? health?.harnesses?.[provider.harness]?.installed : undefined)
  // On the person's own server only a model that passed Test server runs; a gateway names its model.
  const untested = agent.provider === 'endpoint' && !agent.model
  const needsModel = !!providerDef(agent.provider)?.live_models && !agent.model
  return <Section title="Model">
    {providers && !providers.length
      ? <Needs title={`This ${where} has no AI account yet.`}>Agents need an AI to run.
        <Box mt="8px"><Button size="sm" onClick={() => void connect.connectAny()}>Connect an AI provider</Button></Box></Needs>
      : <Box px="8px"><ModelPicker {...picker} /></Box>}
    {provider && <Flex align="center" gap="5px" wrap="wrap" px="8px" {...SMALL}>
      <Flex align="center" gap="4px" color={installed ? 'success.solid' : 'warning.solid'}>{installed && <Check size={12} aria-hidden />}
        {provider.label} · {ENGINE[provider.harness]} · {cloud ? `on ${noProject ? 'its' : 'the project’s'} worker` : installed ? 'installed' : 'not installed'}</Flex>
      <Button variant="link" size="sm" fontSize="12px" disabled={!providers} onClick={() => { setReload(n => n + 1); onCheck() }}>Refresh</Button>
    </Flex>}
    {untested && <Needs title="No model passed Test server.">{UNTESTED}
      <Box mt="8px"><Button size="sm" onClick={() => void connect.test().then(() => setReload(n => n + 1))}>Test your server</Button></Box></Needs>}
    {needsModel && <Text px="8px" {...SMALL} role="note">Choose the {providerLabel(agent.provider)} model this agent runs on.</Text>}
    {setup && !untested && <AgentSetup agent={agent} setup={setup} checked={checked} onCheck={onCheck} />}
    {cloud && <Text px="8px" {...SMALL} role="note">{SIGN_IN_CLOUD_NOTE}</Text>}
    {connect.dialog}
    <Button alignSelf="flex-start" variant="link" size="sm" fontSize="12.5px" ml="8px" onClick={() => navigate(providersHref(scope))}>Manage AI providers ›</Button>
  </Section>
}
