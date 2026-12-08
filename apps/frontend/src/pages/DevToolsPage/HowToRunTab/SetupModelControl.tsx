import { useEffect, useMemo, useState } from 'react'
import { Box, Skeleton, Tooltip, toaster } from '@varic/ui'
import { ModelPicker } from '../../../components/ModelPicker'
import { toCatalogModels } from '../../../components/modelCatalog'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { extractError } from '../../../utils/apiError'
import { MODEL_LOCKED, NEXT_RUN, modelAnnounce, modelFailed, notRunnable, shownModel } from './setupLive'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { SetupModelBlock } from '../../../services/devtoolsService/setupTypes'

// The model setup runs on (R732), beside Auto / Manual in the composer's toolbar: the shared
// picker, saved per project for setup only — the project's coding AI is untouched. It always
// names a provider's model: unpicked, the server's default (the project's AI's middle tier),
// fixed by the first run; none only for a project with no AI. The list is the server's: only
// what this plane can run, so the picker never offers what the run would refuse. Locked while a run works, waits or stops; in
// a turn that ended it is saved for the next run and says so.

export function SetupModelControl({ projectId, block, locked, nextRun, connect }: {
  projectId: number
  /** From `/setup/status/`; undefined until it loads. */
  block?: SetupModelBlock
  locked: boolean
  /** A session is open and keeps the model it started on: a change applies to the next run. */
  nextRun: boolean
  connect?: ProviderConnect
}) {
  const [mine, setMine] = useState<{ to: string; from: string } | null>(null)
  const [said, setSaid] = useState('')
  useEffect(() => { setMine(null) }, [projectId])
  const models = useMemo(() => toCatalogModels(block?.models ?? []), [block?.models])
  const sources = useMemo(() => notRunnable(block?.runnable ?? []), [block?.runnable])

  if (!block) return <Skeleton width="140px" height="24px" />

  const shown = shownModel(mine, block.picked)
  const name = (id: string) => (id ? models.find(m => m.id === id)?.name ?? id : '')
  const choose = (to: string) => {
    if (to === shown) return
    const back = shown
    const save = { to, from: block.picked }
    setMine(save)
    setSaid(modelAnnounce(name(to), nextRun))
    setupApi.setSetupModel(projectId, to).catch((err: unknown) => {
      setMine(m => (m === save ? null : m))
      setSaid(modelAnnounce(name(back), nextRun))
      toaster.create({ description: modelFailed(name(back), extractError(err, '')), type: 'error' })
    })
  }

  const picker = (
    <ModelPicker
      size="sm"
      hideThinking
      models={models}
      value={{ model: shown }}
      onChange={sel => choose(sel.model)}
      connectedProviders={block.connected}
      providerSources={sources}
      connect={connect}
      scope={{ projectId }}
      ariaLabel="Setup model"
      disabledReason={locked ? MODEL_LOCKED : undefined}
    />
  )

  return (
    <Box display="inline-flex" alignItems="center">
      {nextRun && !locked
        ? <Tooltip label={NEXT_RUN} placement="top"><Box display="inline-flex">{picker}</Box></Tooltip>
        : picker}
      <Box as="span" role="status" position="absolute" w="1px" h="1px" overflow="hidden"
        clip="rect(0 0 0 0)" whiteSpace="nowrap">
        {said}
      </Box>
    </Box>
  )
}
