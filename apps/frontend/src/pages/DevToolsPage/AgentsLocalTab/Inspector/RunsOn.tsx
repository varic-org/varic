// The inspector's "Runs on", team workspaces only: an agent with no project picks its worker, a
// project's agent runs on the project's. A personal workspace runs everything on this computer.
import { useEffect, useState } from 'react'
import { Box, Flex, OptionSelect, Text } from '@varic/ui'
import { onBox } from '../../../../services/agentsLocalService'
import type { AgentInput, LocalAgent } from '../../../../services/agentsLocalTypes'
import { boxesApi } from '../../../../services/devtoolsService/boxesApi'
import type { BoxRow } from '../../../../services/devtoolsService/boxesApi'
import { NoWorker } from '../NoWorker'
import { SMALL, Section } from './parts'

interface RunsOnProps {
  agent: LocalAgent
  onSave: (patch: Partial<AgentInput>) => Promise<boolean>
}

export function RunsOn({ agent, onSave }: RunsOnProps) {
  const team = onBox()
  const noProject = agent.project_id === null
  const wsId = agent.workspace_id ?? null
  const [boxes, setBoxes] = useState<BoxRow[]>([])
  useEffect(() => {
    if (team && noProject && wsId !== null) boxesApi.listBoxes(wsId).then(setBoxes).catch(() => setBoxes([]))
  }, [team, noProject, wsId])
  const fallback = boxes.find(b => b.is_default)?.name ?? 'none yet'
  if (!team) return null
  return <Section title="Runs on">
    {noProject && <Box px="8px"><NoWorker workspaceId={wsId} /></Box>}
    {noProject
      ? <Flex align="center" gap="8px" px="8px" pt="4px"><Text flex="1" {...SMALL}>Worker</Text>
        <Box w="190px"><OptionSelect size="sm" aria-label="Worker" value={String(agent.box_id ?? '')}
          items={[{ value: '', label: `Workspace default (${fallback})` },
            ...boxes.map(b => ({ value: String(b.id), label: b.online ? b.name : `${b.name} · offline` }))]}
          // Another worker holds other logins: its model is picked again there.
          onValueChange={v => void onSave({ box_id: v ? Number(v) : null, provider: '', model: '' })} /></Box></Flex>
      : <Text px="8px" {...SMALL}>On its project’s worker.</Text>}
  </Section>
}
