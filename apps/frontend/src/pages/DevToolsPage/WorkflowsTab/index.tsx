// The workflows tab, split into siblings (see CODEBASE_RULEBOOK.md). This file is
// the tab shell only; the builder canvas, the node inspector and the graph helpers
// each live next door.

import { useState, useEffect, useCallback, useRef } from 'react'
import { Box, Text } from '../../../design-system'
import { workflowService } from '../../../services/workflowService'
import type { WorkflowDef } from '../../../services/workflowService'
import { useProjectRepo } from './useProjectRepo'
import { WorkflowList } from './WorkflowListView'
import { isPointerDef } from './workflowPointer'
import { WorkflowBuilder } from './WorkflowBuilder'
import type { View } from './WorkflowRunsView'

export default function WorkflowsTab({ projectId, isLocal = false, initialRunId = null }: { projectId: number; isLocal?: boolean; initialRunId?: number | null }) {
  const [defs, setDefs] = useState<WorkflowDef[]>([])
  const [view, setView] = useState<View>({ mode: 'list' })
  // A failed refresh must LEAVE the list alone. `setDefs([])` renders "No workflows yet"
  // — telling someone with five workflows, who just ran one, that they have none. It was
  // survivable while this only ran on mount; firing a run now refreshes on every settle,
  // so a backend blip mid-run would blank the page under them.
  //
  // A project on this computer has no extension (Settings › Site origins says so): its
  // built-in "Extension builds" row is a workflow nothing can trigger, so it is not listed.
  const loadDefs = useCallback(() => {
    workflowService.listDefinitions(projectId)
      .then(ds => setDefs(isLocal ? ds.filter(d => !isPointerDef(d)) : ds))
      .catch(() => {})
  }, [projectId, isLocal])
  useEffect(() => { loadDefs() }, [loadDefs])
  // The project's repo, for the row popover's pasted-URL mismatch check.
  const connRepo = useProjectRepo(projectId)

  /**
   * `?run=<id>` — a link from outside the app, opened at the run it names.
   *
   * WHY IT NEEDS A ROUND TRIP. The builder is opened AROUND a definition (its canvas is the
   * graph), and the link carries only a run. `getRun` answers which workflow it belongs to;
   * `definition_id` on the run row exists for exactly this.
   *
   * ONCE. The effect depends on `defs`, which is reloaded every time the builder is exited,
   * so without the latch a designer who navigated back to the list would be thrown into the
   * run again — a back button that does not go back.
   *
   * WHAT HAPPENS WHEN IT CANNOT BE RESOLVED — a deleted run, a run in another project, a
   * definition since deleted (the FK is SET_NULL): the LIST stays on screen and says so.
   * The alternative, opening a blank builder, would look like the workflow had been emptied.
   */
  const deepLinked = useRef(false)
  const [deepLinkNote, setDeepLinkNote] = useState('')
  // Guarded on UNMOUNT, never on a re-run of the effect. The obvious `let live = true` +
  // `return () => { live = false }` is wrong HERE and it cost a browser run to find: the
  // effect depends on `defs`, `loadDefs` resolves more than once (StrictMode double-invokes
  // on mount, and every builder exit refreshes), so the second `setDefs` gives a new array
  // identity, re-runs the effect, and its cleanup clears the flag on the fetch that is STILL
  // IN FLIGHT — while the once-latch stops the re-run from starting another. The deep link
  // then resolved or not depending on which response won a race. A ref that only flips when
  // the tab actually goes away has none of that.
  // Re-armed in the BODY, not just initialised: StrictMode mounts, runs effects, runs their
  // cleanups, and mounts again — an empty-bodied effect whose cleanup clears the ref leaves
  // it false for the rest of the tab's life, and every deep link silently does nothing.
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    if (deepLinked.current || initialRunId == null || defs.length === 0) return
    deepLinked.current = true
    workflowService.getRun(initialRunId, projectId)
      .then(run => {
        if (!mounted.current) return
        const def = defs.find(d => d.id === run.definition_id)
        if (def) setView({ mode: 'builder', def, initialView: 'runs', initialRunId })
        else setDeepLinkNote(`Run #${initialRunId} is not one of this project's workflows.`)
      })
      .catch(() => {
        if (mounted.current) {
          setDeepLinkNote(`Run #${initialRunId} could not be opened — it may have been deleted.`)
        }
      })
  }, [initialRunId, defs, projectId])

  const setActive = async (d: WorkflowDef, active: boolean) => {
    await workflowService.updateDefinition(d.id, {
      project_id: projectId, name: d.name, nodes: d.nodes, edges: d.edges, is_active: active,
    }).catch(() => {})
    loadDefs()
  }

  if (view.mode === 'builder') {
    // The built-in Pointer opens VIEW-ONLY: no Save/Activate/Run, read-only inspector
    // (the graph ships with Varic; the stored copy is never edited from here).
    return <WorkflowBuilder projectId={projectId} isLocal={isLocal} def={view.def} allDefs={defs} initialView={view.initialView} initialRunId={view.initialRunId}
      readOnly={view.def !== undefined && isPointerDef(view.def)}
      onDefsRefresh={loadDefs} onExit={() => { setView({ mode: 'list' }); loadDefs() }} />
  }
  return (
    <>
      {deepLinkNote !== '' && (
        <Box px="22px" pt="16px">
          <Text fontSize="13px" color="fg.muted">{deepLinkNote}</Text>
        </Box>
      )}
      <WorkflowList defs={defs} projectId={projectId} connRepo={connRepo}
        onSetActive={setActive} onDefsRefresh={loadDefs}
        onCreate={() => setView({ mode: 'builder' })}
        onOpen={(d, opts) => setView({ mode: 'builder', def: d, initialView: opts?.view, initialRunId: opts?.runId })} />
    </>
  )
}
