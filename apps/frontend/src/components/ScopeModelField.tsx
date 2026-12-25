// A project's or a workspace's model: the one its pickers open on. Project Settings › AI and
// Workspace settings › Pre-selected model draw it; any picker may still pick any other model.
import { useEffect, useState } from 'react'
import { Box, Flex, Text } from '@varic/ui'
import { Info } from '@varic/ui/icons'
import { ModelPicker } from './ModelPicker'
import { toCatalogModels } from './modelCatalog'
import type { CatalogModel } from './modelCatalog'
import { MODEL_RUNTIMES } from './runnableRuntimes'
import { useConnectProvider } from './ConnectProvider'
import { heldProviders } from './ConnectProvider/held'
import { devtoolsService } from '../services'
import { extractError } from '../utils/apiError'

export const MODEL_LABEL = 'Pre-selected model'

export const modelNote = (scope: 'project' | 'workspace'): [string, string] => [
  'You can switch to any model at any time, in any chat or agent.',
  `New chats and agents ${scope === 'project' ? 'in this project' : 'outside a project'} start on this model.`,
]

/** What the pre-selected model is, and that it never locks a chat or agent to it. */
export function ModelNote({ scope }: { scope: 'project' | 'workspace' }) {
  const [lead, rest] = modelNote(scope)
  return (
    <Flex gap="10px" align="flex-start" mt="12px" p="12px 14px" borderRadius="8px" bg="accent.subtle"
      fontSize="14px" color="fg.default" maxW="560px">
      <Box mt="3px" flexShrink={0} color="accent.solid"><Info size={16} /></Box>
      <Box><Text fontWeight={600}>{lead}</Text><Text>{rest}</Text></Box>
    </Flex>
  )
}

export function ScopeModelField({ scope }: { scope: { projectId: number } | { workspaceId: number } }) {
  const projectId = 'projectId' in scope ? scope.projectId : null
  const workspaceId = 'workspaceId' in scope ? scope.workspaceId : null
  const [models, setModels] = useState<CatalogModel[]>([])
  const [model, setModel] = useState('')
  const [connected, setConnected] = useState<string[] | null | undefined>(null)
  const [reads, setReads] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let live = true
    devtoolsService.listModels(projectId, workspaceId)
      .then(d => { if (live) { setModels(toCatalogModels(d.models)); setModel(d.model) } })
      .catch(e => { if (live) setError(extractError(e, 'Couldn’t read the models.')) })
    heldProviders(projectId, workspaceId)
      .then(s => { if (live) setConnected(s) })
      .catch(() => { if (live) setConnected(undefined) })
    return () => { live = false }
  }, [projectId, workspaceId, reads])

  const connect = useConnectProvider({ projectId, workspaceId, onChanged: () => setReads(n => n + 1) })

  const save = (next: string) => {
    if (!next || next === model || busy) return
    const was = model
    setModel(next)
    setBusy(true)
    setError('')
    const saved = projectId !== null
      ? devtoolsService.updateProjectModel(projectId, next).then(p => p.model)
      : devtoolsService.setWorkspaceModel(workspaceId!, next).then(w => w.model)
    saved.then(setModel)
      .catch(e => { setModel(was); setError(extractError(e, 'That didn’t save. Try again.')) })
      .finally(() => setBusy(false))
  }

  return (
    <Box maxW="760px">
      <Flex align="center" gap="16px" wrap="wrap">
        <Text fontSize="15px" fontWeight={600}>{MODEL_LABEL}</Text>
        <ModelPicker models={models} value={{ model }} onChange={sel => save(sel.model)}
          connectedProviders={connected} connect={connect} runnableRuntimes={MODEL_RUNTIMES}
          scope={scope} hideThinking disabled={busy} ariaLabel={MODEL_LABEL} />
      </Flex>
      <ModelNote scope={projectId !== null ? 'project' : 'workspace'} />
      {error && <Text role="alert" color="danger.solid" fontSize="13px" mt="6px">{error}</Text>}
      {connect.dialog}
    </Box>
  )
}
