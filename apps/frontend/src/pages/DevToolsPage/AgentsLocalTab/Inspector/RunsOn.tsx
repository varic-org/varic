// The inspector's "Runs on": where it runs, locked with its reason; an agent with no project also
// picks its worker. A project's agent runs on the project's worker, so it has no choice here.
import { useEffect, useState } from 'react'
import { Box, Flex, HelpPopover, OptionSelect, Text } from '@varic/ui'
import { onBox } from '../../../../services/agentsLocalService'
import type { AgentInput, LocalAgent } from '../../../../services/agentsLocalTypes'
import { boxesApi } from '../../../../services/devtoolsService/boxesApi'
import type { BoxRow } from '../../../../services/devtoolsService/boxesApi'
import { FIXED_HELP, RUNS, RunsDetail } from '../runsWhere'
import { SMALL, Section } from './parts'

interface RunsOnProps {
  agent: LocalAgent
  workspace: string
  onSave: (patch: Partial<AgentInput>) => Promise<boolean>
}

export function RunsOn({ agent, workspace, onSave }: RunsOnProps) {
  const runs = onBox() ? 'cloud' : 'computer'
  const { Icon } = RUNS[runs]
  const noProject = agent.project_id === null
  const wsId = agent.workspace_id ?? null
  const [boxes, setBoxes] = useState<BoxRow[]>([])
  useEffect(() => {
    if (noProject && wsId !== null) boxesApi.listBoxes(wsId).then(setBoxes).catch(() => setBoxes([]))
  }, [noProject, wsId])
  const fallback = boxes.find(b => b.is_default)?.name ?? (runs === 'cloud' ? 'none yet' : 'this computer')
  return <Section title="Runs on">
    <Flex align="center" gap="8px" px="8px" fontSize="13.5px"><Icon size={14} aria-hidden /><Text>{RUNS[runs].fact} · can’t be changed</Text>
      <HelpPopover label="Where it runs"><Text fontSize="13px" lineHeight="1.5">{FIXED_HELP}</Text></HelpPopover></Flex>
    <Box px="8px"><RunsDetail runs={runs} workspace={workspace} workspaceId={noProject ? wsId : null} /></Box>
    {noProject
      ? <Flex align="center" gap="8px" px="8px" pt="4px"><Text flex="1" {...SMALL}>Worker</Text>
        <Box w="190px"><OptionSelect size="sm" aria-label="Worker" value={String(agent.box_id ?? '')}
          items={[{ value: '', label: `Workspace default (${fallback})` },
            ...boxes.map(b => ({ value: String(b.id), label: b.online ? b.name : `${b.name} · offline` }))]}
          // Another worker holds other logins: its model is picked again there.
          onValueChange={v => void onSave({ box_id: v ? Number(v) : null, provider: '', model: '' })} /></Box></Flex>
      : runs === 'cloud' && <Text px="8px" {...SMALL}>On its project’s worker.</Text>}
  </Section>
}
