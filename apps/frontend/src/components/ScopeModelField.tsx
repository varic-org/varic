// A project's or a workspace's model: the one its pickers open on. Project Settings › AI and
// Workspace settings › Model draw it; any picker may still pick any other model.
import { useEffect, useState } from 'react'
import { Box, Field, Text } from '@varic/ui'
import { ModelPicker } from './ModelPicker'
import { toCatalogModels } from './modelCatalog'
import type { CatalogModel } from './modelCatalog'
import { MODEL_RUNTIMES } from './runnableRuntimes'
import { useConnectProvider } from './ConnectProvider'
import { heldProviders } from './ConnectProvider/held'
import { devtoolsService } from '../services'
import { extractError } from '../utils/apiError'

export const modelHelper = (scope: 'project' | 'workspace'): string =>
  `Pre-selected in this ${scope}'s pickers. You can change it any time, and use any other model anywhere.`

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
      <Field label="Model" helperText={modelHelper(projectId !== null ? 'project' : 'workspace')} maxW="360px">
        <ModelPicker models={models} value={{ model }} onChange={sel => save(sel.model)}
          connectedProviders={connected} connect={connect} runnableRuntimes={MODEL_RUNTIMES}
          scope={scope} hideThinking disabled={busy} ariaLabel="Model" />
      </Field>
      {error && <Text role="alert" color="danger.solid" fontSize="13px" mt="6px">{error}</Text>}
      {connect.dialog}
    </Box>
  )
}
