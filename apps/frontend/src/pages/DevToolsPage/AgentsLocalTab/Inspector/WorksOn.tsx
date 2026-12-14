// "Works on" in Can touch: its own folder, a folder on this computer, or a project of where it
// runs. The project stays a choice until the agent is used (a run or a trigger); moving it starts
// its worker, model and sources over at the new place. Then it shows read only.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, OptionSelect, Text } from '@varic/ui'
import { onBox } from '../../../../services/agentsLocalService'
import type { AgentInput, LocalAgent } from '../../../../services/agentsLocalTypes'
import { devtoolsService } from '../../../../services/devtoolsService'
import type { Project } from '../../../../services/devtoolsService'
import { placeable } from '../agentScope'

const FOLDER = 'folder'
const tail = (dir: string) => dir.split(/[\\/]/).filter(Boolean).pop() ?? dir

interface WorksOnProps {
  agent: LocalAgent
  /** Nothing has run it or starts it yet: its project can still change. */
  untouched: boolean
  onSave: (patch: Partial<AgentInput>) => void
}

export function WorksOn({ agent, untouched, onSave }: WorksOnProps) {
  const cloud = onBox()
  const noProject = agent.project_id === null
  const pickable = !cloud && !!window.varic?.pickFolder
  const wsId = agent.workspace_id ?? null
  const [projects, setProjects] = useState<Project[]>([])
  useEffect(() => {
    if (!untouched) return
    devtoolsService.listProjects().then(ps => setProjects(placeable(ps, wsId, cloud, agent.project_id ?? undefined))).catch(() => setProjects([]))
  }, [untouched, wsId, cloud, agent.project_id])
  const pickFolder = () => void window.varic?.pickFolder().then(r => {
    const dir = (r as { dir?: string } | null)?.dir
    if (dir) onSave(noProject ? { workdir: dir } : { project_id: null, workdir: dir })
  })
  const choose = (v: string) => v === FOLDER ? pickFolder()
    : v.startsWith('project:') ? onSave({ project_id: Number(v.slice(8)) })
      : onSave(noProject ? { workdir: '' } : { project_id: null, workdir: '' })
  const editable = untouched || (noProject && pickable)
  const items = [{ value: '', label: 'Its own folder' },
    ...(pickable ? [{ value: FOLDER, label: agent.workdir ? tail(agent.workdir) : 'A folder on this computer…' }] : []),
    ...(untouched ? projects.map(p => ({ value: `project:${p.id}`, label: `Project · ${p.name}` })) : [])]
  return <>
    <Flex align="center" gap="8px" px="8px" fontSize="13px">
      <Text flexShrink={0} color="fg.muted">Works on</Text>
      {editable
        ? <Box flex="1" minW="0"><OptionSelect size="sm" aria-label="Works on" items={items} onValueChange={choose}
          value={noProject ? (agent.workdir ? FOLDER : '') : `project:${agent.project_id}`} /></Box>
        : <Text flex="1" textAlign="right" truncate>{noProject ? (agent.workdir ? tail(agent.workdir) : 'Its own folder') : 'Its project’s repo'}</Text>}
    </Flex>
    {agent.workdir && !cloud && <Flex align="center" gap="8px" px="8px">
      <Text flex="1" minW="0" fontFamily="mono" fontSize="11.5px" color="fg.muted" wordBreak="break-all">{agent.workdir}</Text>
      {noProject && pickable && <Button variant="link" size="sm" fontSize="12px" onClick={pickFolder}>Change</Button>}</Flex>}
  </>
}
