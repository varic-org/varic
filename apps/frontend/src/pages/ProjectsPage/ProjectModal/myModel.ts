// "My model" in the create wizard: a model server the user runs, tested before there is a
// project to store it on.
//
// My model's connect form (`ConnectProvider/server/ConnectForm.tsx`) tests AND saves against a
// project. Here there is none yet, so the run is project-less and the save is the page's,
// right after create (`ProjectsPage.storeCreateExtras`), standing on that run (R553). A
// refusal there is a caveat on the project, never a failed create.
//
// `payload` gates Create (`stepGate.serverUnready`): it is set only once a run finished with
// nothing blocking, for the values as they stand now. Only Create is gated, not Next.
import { useState } from 'react'
import type { EndpointIn } from '../../../services/endpointTypes'
import type { EndpointChecks } from '../../../components/ConnectProvider/server/useEndpointChecks'
import { useEndpointChecks } from '../../../components/ConnectProvider/server/useEndpointChecks'
import { canSave, staleFor } from '../../../components/ConnectProvider/server/endpointChecks'
import { canTest } from '../../../components/ConnectProvider/server/endpointState'

export interface MyModelState {
  url: string
  key: string
  model: string
  checks: EndpointChecks
  /** The model the results are not for any more ('' when current). */
  stale: string
  canTest: boolean
  /** The connection to store once there is a project, with the run it stands on: null
   *  until a run finished with nothing blocking, for the values as they stand now. */
  payload: EndpointIn | null
  setUrl: (v: string) => void
  setKey: (v: string) => void
  setModel: (v: string) => void
  test: () => void
  /** Back to untouched: the block was removed, so nothing it held may reach Create. */
  reset: () => void
}

export function useMyModel(): MyModelState {
  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const [model, setModel] = useState('')
  const checks = useEndpointChecks()
  const { run, tested } = checks
  const stale = staleFor(run, tested?.model, model)
  const payload = !stale && tested && canSave(run) ? { ...tested, check_run_id: run?.run_id } : null

  const edit = (set: (v: string) => void) => (value: string) => {
    set(value)
    checks.clear()
  }

  const test = () => {
    if (!checks.running) checks.start(null, { base_url: url.trim(), token: key, model: model.trim() })
  }

  const reset = () => {
    setUrl(''); setKey(''); setModel(''); checks.clear()
  }

  return {
    url, key, model, checks, stale, payload,
    canTest: canTest(url),
    setUrl: edit(setUrl), setKey: edit(setKey), setModel, test, reset,
  }
}
