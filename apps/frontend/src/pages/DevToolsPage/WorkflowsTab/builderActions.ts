// What the builder's buttons DO: save a draft, activate, run, stop, settle a gate.
//
// A factory, not a hook — it declares none, so it can be called at the point the
// component used to declare these closures without moving a single hook.

import type { Dispatch, MutableRefObject, SetStateAction } from 'react'
import type { Edge } from '@xyflow/react'
import { workflowService } from '../../../services/workflowService'
import type { GateProposal, ReviewVerdict, WorkflowRunDetail } from '../../../services/workflowService'
import { extractError } from '../../../utils/apiError'
import type { StageNodeT } from './workflowCanvas'
import { flowToPayload } from './builderGraph'

/** How often ▶ Run looks for the run it just started. */
const FOLLOW_MS = 1000

interface ActionDeps {
  projectId: number
  name: string
  nodes: StageNodeT[]
  edges: Edge[]
  activeRun: WorkflowRunDetail | null
  setActiveRun: Dispatch<SetStateAction<WorkflowRunDetail | null>>
  setRunning: Dispatch<SetStateAction<boolean>>
  setStopping: Dispatch<SetStateAction<boolean>>
  setSaving: Dispatch<SetStateAction<boolean>>
  setNotice: Dispatch<SetStateAction<string>>
  setSelId: Dispatch<SetStateAction<string | null>>
  setSelEdgeId: Dispatch<SetStateAction<string | null>>
  setBuilderView: Dispatch<SetStateAction<'build' | 'runs'>>
  defIdRef: MutableRefObject<number | undefined>
  activeRef: MutableRefObject<boolean>
  refreshActiveRun: () => void
  openRun: (id: number) => void
  closeRunPop: () => void
  onExit: () => void
  onDefsRefresh: () => void
}

function builderActions({
  projectId, name, nodes, edges, activeRun, setActiveRun, setRunning, setStopping,
  setSaving, setNotice, setSelId, setSelEdgeId, setBuilderView, defIdRef, activeRef,
  refreshActiveRun, openRun, closeRunPop, onExit, onDefsRefresh,
}: ActionDeps) {
  const stopRun = async () => {
    if (!activeRun) return
    setStopping(true); setNotice('')
    try {
      const r = await workflowService.cancelRun(activeRun.id, projectId)
      setActiveRun(cur => cur?.id === r.id ? r : cur) // render the returned status — never overwrite a real terminal one
      onDefsRefresh()
    } catch (e) {
      const status = (e as { response?: { status?: number } }).response?.status
      refreshActiveRun() // 409 = already settled; show the real terminal status
      if (status !== 409) setNotice('Could not stop the run.')
    } finally { setStopping(false) }
  }

  // The model is a required field, and the backend rejects a definition without it
  // on both hosts. Say WHICH node and select it — a disabled button with no reason
  // is the same dead end as the blank field this replaces.
  const modellessAgent = () => nodes.find(n => n.data.kind === 'agent' && !(n.data.cfg?.model ?? '').trim())
  const blockedOnModel = (): boolean => {
    const bad = modellessAgent()
    if (!bad) return false
    setSelId(bad.id); setSelEdgeId(null)
    setNotice(`Could not save — pick a model for '${bad.data.label}'.`)
    return true
  }

  // The server's own sentence for a refused save, and the step it names selected.
  const refused = (e: unknown, fallback: string) => {
    const said = extractError(e, fallback)
    const step = nodes.find(n => n.data.label && said.includes(`'${n.data.label}'`))
    if (step) { setSelId(step.id); setSelEdgeId(null) }
    setNotice(said.startsWith('Could') ? said : `Could not save — ${said}`)
  }

  const persist = async (active: boolean, stay: boolean) => {
    if (blockedOnModel()) return
    setSaving(true); setNotice('')
    try {
      const payload = flowToPayload(projectId, name, { active }, nodes, edges)
      if (defIdRef.current) await workflowService.updateDefinition(defIdRef.current, payload)
      else { const created = await workflowService.createDefinition(payload); defIdRef.current = created.id }
      activeRef.current = active   // keep ▶ Run's payload truthful after a Save/Activate
      if (stay) { setNotice(active ? 'Activated ✓' : 'Saved draft ✓'); setSaving(false) }
      else onExit()
    } catch (e) { refused(e, 'Could not save the workflow.'); setSaving(false) }
  }

  const runNow = async (triggerPayload?: Record<string, unknown>) => {
    // The builder saves before it runs (the canvas may be dirty), so the same gate
    // applies — otherwise the save 400s and the user gets "could not run" for a
    // reason that is nothing to do with running.
    if (blockedOnModel()) { closeRunPop(); return }
    setRunning(true); setNotice('')
    try {
      // Running a workflow must not CHANGE it. Carry the definition's real
      // activeness through the save-before-run, or ▶ Run turns an active
      // workflow into a draft and its PR webhook stops firing.
      const payload = flowToPayload(projectId, name, { active: activeRef.current }, nodes, edges)
      let id = defIdRef.current
      if (id) await workflowService.updateDefinition(id, payload)
      else { const created = await workflowService.createDefinition(payload); id = created.id; defIdRef.current = id }
      const defId = id
      const latest = () => workflowService.listRuns(projectId, { definitionId: defId, limit: 1 }).then(rows => rows[0]?.id ?? 0)
      const before = await latest().catch(() => 0)
      const request = workflowService.runDefinition(defId, projectId,
        triggerPayload && Object.keys(triggerPayload).length ? { trigger_payload: triggerPayload } : undefined)
      // The run executes inside that request, but its row exists within a second: open the
      // run the moment it appears, so its steps and Stop run are there while it works.
      closeRunPop()
      const follow = setInterval(() => {
        latest().then(runId => {
          if (runId <= before) return
          clearInterval(follow); openRun(runId); setBuilderView('runs')
        }).catch(() => {})
      }, FOLLOW_MS)
      try { setActiveRun(await request) } finally { clearInterval(follow) }
      setBuilderView('runs')
    } catch (e) {
      // A TIMEOUT IS NOT A FAILURE. The run executes inside the request, so when the
      // client gives up the server is still going — it was reporting "could not run"
      // for runs that went on to park at a gate with findings. Say what is true and
      // send them where they can watch it, rather than making them re-run work that
      // is already happening.
      const err = e as { code?: string }
      if (err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT') {
        setNotice('Still running — this review is taking a while. Watch it in Runs; '
                  + 'do not start it again or you will review the PR twice.')
        setBuilderView('runs')
      } else {
        refused(e, 'Could not run the workflow.')
      }
    } finally { setRunning(false); closeRunPop() }
  }

  const approveRun = async (indices: number[], verdict?: ReviewVerdict) => {
    if (!activeRun) return
    setRunning(true); setNotice('')
    try {
      const gp = (activeRun.node_runs.find(nr => nr.status === 'awaiting_approval')
        ?.outputs?.proposals as GateProposal[] | undefined)?.[0]
      setActiveRun(await workflowService.approveGate(activeRun.id, indices, projectId, verdict))
      // Success feedback. A review post shows the posted-review banner instead (it
      // carries the PR link); this covers rejects and non-review gates.
      setNotice(indices.length === 0
        ? (gp?.kind === 'reply_proposal' ? 'Skipped — no replies posted. The rest of the run continues.'
          : 'Rejected — nothing was posted.')
        : 'Approved ✓')
    } catch (e) {
      // Never fail silently — surface the reason (e.g. GitHub rejecting the review).
      setNotice((e as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Could not apply your decision.')
    } finally { setRunning(false) }
  }

  return { approveRun, persist, runNow, stopRun }
}

export { builderActions }
