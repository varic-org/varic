// The workflows tab, split into siblings (see CODEBASE_RULEBOOK.md). This file is
// the tab shell only; the builder canvas, the node inspector and the graph helpers
// each live next door.

import { useState, useEffect, useCallback, useRef } from 'react'
import { Box, Text } from '../../../design-system'
import { workflowService } from '../../../services/workflowService'
import type { WorkflowDef, WorkflowRunDetail } from '../../../services/workflowService'
import { useProjectRepo } from './useProjectRepo'
import { WorkflowList } from './WorkflowListView'
import { WorkflowBuilder } from './WorkflowBuilder'
import { DetachedRun } from './DetachedRun'
import type { View } from './WorkflowRunsView'

export default function WorkflowsTab({ projectId, isLocal = false, initialRunId = null }: { projectId: number; isLocal?: boolean; initialRunId?: number | null }) {
  const [defs, setDefs] = useState<WorkflowDef[]>([])
  const [view, setView] = useState<View>({ mode: 'list' })
  // A failed refresh LEAVES the list alone: `setDefs([])` would tell someone with five
  // workflows, mid-run, that they have none.
  // `loaded` tells "no workflows" from "not answered yet": a `?run=` link is only judged
  // against a list the server has actually sent.
  const [loaded, setLoaded] = useState(false)
  const loadDefs = useCallback(() => {
    workflowService.listDefinitions(projectId).then(d => { setDefs(d); setLoaded(true) }).catch(() => {})
  }, [projectId])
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
   * A RUN WHOSE WORKFLOW IS GONE (the FK is SET_NULL) has no canvas to open on, so it is
   * shown above the list, read-only. A blank builder would look like an emptied workflow.
   *
   * A RUN THAT CANNOT BE FETCHED — deleted, or another project's (the server answers 404
   * for both): the list stays on screen and says so, with or without workflows in it.
   */
  const deepLinked = useRef(false)
  const [deepLinkNote, setDeepLinkNote] = useState('')
  const [detached, setDetached] = useState<WorkflowRunDetail | null>(null)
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
    if (deepLinked.current || initialRunId == null || !loaded) return
    deepLinked.current = true
    workflowService.getRun(initialRunId, projectId)
      .then(run => {
        if (!mounted.current) return
        const def = defs.find(d => d.id === run.definition_id)
        if (def) setView({ mode: 'builder', def, initialView: 'runs', initialRunId })
        else setDetached(run)
      })
      .catch(() => {
        if (mounted.current) {
          setDeepLinkNote(`Run #${initialRunId} could not be opened — it may have been deleted.`)
        }
      })
  }, [initialRunId, defs, loaded, projectId])

  const setActive = async (d: WorkflowDef, active: boolean) => {
    await workflowService.updateDefinition(d.id, {
      project_id: projectId, name: d.name, nodes: d.nodes, edges: d.edges, is_active: active,
    }).catch(() => {})
    loadDefs()
  }

  if (view.mode === 'builder') {
    return <WorkflowBuilder projectId={projectId} isLocal={isLocal} def={view.def} initialView={view.initialView} initialRunId={view.initialRunId}
      onDefsRefresh={loadDefs} onExit={() => { setView({ mode: 'list' }); loadDefs() }} />
  }
  return (
    <>
      {deepLinkNote !== '' && (
        <Box px="22px" pt="16px">
          <Text fontSize="13px" color="fg.muted">{deepLinkNote}</Text>
        </Box>
      )}
      {detached && <DetachedRun run={detached} onClose={() => setDetached(null)} />}
      <WorkflowList defs={defs} projectId={projectId} connRepo={connRepo}
        onSetActive={setActive} onDefsRefresh={loadDefs}
        onCreate={() => setView({ mode: 'builder' })}
        onOpen={(d, opts) => setView({ mode: 'builder', def: d, initialView: opts?.view, initialRunId: opts?.runId })} />
    </>
  )
}
