// The builder canvas: the state, the effects and the wiring. What it composes are flat
// siblings in this directory — builderGraph (the id counters and the node/edge
// factories that write them), builderEdits (every change to the graph), builderActions
// (save / run / stop / gate) and builderView (the element tree).

import { useRef, useState, useEffect, useCallback, useMemo } from 'react'
import type { MouseEvent as ReactMouseEvent } from 'react'
import { useNodesState, useEdgesState, MarkerType } from '@xyflow/react'
import type { Edge, Connection, FinalConnectionState } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { workflowService } from '../../../services/workflowService'
import type { WorkflowDef, WorkflowRunDetail, ToolRow } from '../../../services/workflowService'
import { skillService } from '../../../services/skillService'
import type { Skill } from '../../../services/skillService'
import { connectionService } from '../../../services/connectionService'
import type { Connection as Conn } from '../../../services/connectionService'
import { devtoolsService } from '../../../services'
import type { HarnessModel } from '../../../services/devtoolsService'
import { connectedProvidersFrom } from '../../../components/ModelPicker'
import { useConnectProvider } from '../../../components/ConnectProvider'
import type { StageNodeT } from './workflowCanvas'
import { useCanvasPalette, edgeBranch } from './workflowCanvas'
import { loopBands } from './workflowGeometry'
import { declaredInputs } from './workflowRunInputs'
import { isLiveStatus } from './workflowFormat'
import { defDisplayName, isPointerDef } from './workflowPointer'
import { runCost, repeatTargetsFor, linkProblems, upstreamRefsFor } from './workflowShapes'
import type { AddCtxVal, AddFn, InsertFn } from './context'
import { duplicateNode, flowFromDef, buildTemplate, toWfNode, useOnConnect } from './builderGraph'
import { graphEdits } from './builderEdits'
import { builderActions } from './builderActions'
import { renderBuilder } from './builderView'
import type { ConnectionsStatus } from './sourcesMode'
import { useProjectRepo } from './useProjectRepo'

const NO_SKILLS: Skill[] = []

function WorkflowBuilder({ projectId, isLocal, def, allDefs = [], initialView, initialRunId, readOnly = false, onDefsRefresh, onExit }: { projectId: number; isLocal: boolean; def?: WorkflowDef; allDefs?: WorkflowDef[]; initialView?: 'build' | 'runs'; initialRunId?: number; readOnly?: boolean; onDefsRefresh: () => void; onExit: () => void }) {
  const cp = useCanvasPalette()
  // Pointer-ness drives the WORDS (display name, "Waiting for runner"); `readOnly`
  // drives the CHROME (hidden Save/Activate/Run, read-only inspector). They coincide
  // today, but each reads from its own source so neither borrows the other's meaning.
  const pointer = def !== undefined && isPointerDef(def)
  const displayName = def !== undefined ? defDisplayName(def) : 'Untitled workflow'
  const initial = useMemo(() => def ? flowFromDef(def) : buildTemplate('blank'), [def])
  const [nodes, setNodes, onNodesChange] = useNodesState<StageNodeT>(initial.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(initial.edges)
  const [name, setName] = useState(def?.name ?? 'Untitled workflow')
  const [tmpl, setTmpl] = useState('')
  const [selId, setSelId] = useState<string | null>(null)
  const [selEdgeId, setSelEdgeId] = useState<string | null>(null)
  const [pal, setPal] = useState<{ x: number; y: number } | null>(null)
  const [palQ, setPalQ] = useState('')
  const [pendingEdge, setPendingEdge] = useState<{ id: string; source: string; target: string; label?: string } | null>(null)
  const [pendingFrom, setPendingFrom] = useState<{ source: string; opt?: string } | null>(null)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const [loadedSkills, setSkills] = useState<Skill[] | null>(null)
  const skills = loadedSkills ?? NO_SKILLS
  const [skillsModal, setSkillsModal] = useState(false)
  const [models, setModels] = useState<HarnessModel[]>([])
  const [agentRuntimes, setAgentRuntimes] = useState<string[] | undefined>(undefined)
  const [connectedProviders, setConnectedProviders] = useState<string[] | undefined>(undefined)
  const defIdRef = useRef<number | undefined>(def?.id)
  // The definition's persisted activeness. A ref, not state: nothing renders from
  // it — it exists so a save that isn't ABOUT activation (▶ Run) can't change it.
  const activeRef = useRef<boolean>(def?.is_active ?? false)
  const [activeRun, setActiveRun] = useState<WorkflowRunDetail | null>(null)
  const [running, setRunning] = useState(false)
  const [builderView, setBuilderView] = useState<'build' | 'runs'>(initialView ?? 'build')
  const openRun = useCallback((id: number) => {
    workflowService.getRun(id, projectId).then(setActiveRun).catch(() => {})
  }, [projectId])
  // Deep-link: opened from the listing's "open ↗" — load that run once on mount.
  const deepLinkedRef = useRef(false)
  useEffect(() => {
    if (deepLinkedRef.current) return
    deepLinkedRef.current = true
    if (initialRunId != null) openRun(initialRunId)
  }, [initialRunId, openRun])
  // poll a live run's detail every 5s while its panel is open; on the flip to terminal, sync the listing once
  const activeRunId = activeRun?.id
  const activeRunLive = activeRun != null && isLiveStatus(activeRun.status)
  useEffect(() => {
    if (activeRunId == null || !activeRunLive) return
    const t = setInterval(() => {
      workflowService.getRun(activeRunId, projectId).then(r => {
        setActiveRun(cur => cur?.id === activeRunId ? r : cur)
        if (!isLiveStatus(r.status)) onDefsRefresh()
      }).catch(() => {})
    }, 5000)
    return () => clearInterval(t)
  }, [activeRunId, activeRunLive, projectId, onDefsRefresh])
  // The step the bottom dock shows, pinned to the run it was picked in: a new run arriving
  // under the same selection would otherwise open its dock on a step nobody clicked.
  const [dock, setDock] = useState<{ runId: number; nodeId: string } | null>(null)
  const dockNodeId = dock != null && dock.runId === activeRunId ? dock.nodeId : null
  const selectDockNode = useCallback((id: string | null) => {
    setDock(id != null && activeRunId != null ? { runId: activeRunId, nodeId: id } : null)
  }, [activeRunId])
  const closeRun = useCallback(() => { setActiveRun(null); setRunning(false); setDock(null) }, [])
  // `Edit step`: the run closes, the canvas returns to Build, and the Inspector opens on it.
  const editStep = useCallback((id: string) => {
    closeRun(); setBuilderView('build'); setSelId(id); setSelEdgeId(null)
  }, [closeRun])
  const [runRefreshing, setRunRefreshing] = useState(false)
  const refreshActiveRun = useCallback(() => {
    if (activeRunId == null) return
    setRunRefreshing(true)
    workflowService.getRun(activeRunId, projectId)
      .then(r => setActiveRun(cur => cur?.id === activeRunId ? r : cur))
      .catch(() => {}).finally(() => setRunRefreshing(false))
  }, [activeRunId, projectId])
  // Stop run — the first cancel mechanism. No confirm dialog (recoverable-ish,
  // product precedent: Deactivate / gate Reject are single-click too).
  const [stopping, setStopping] = useState(false)

  const projectRepo = useProjectRepo(projectId)
  const loadSkills = useCallback(() => { skillService.list({ project_id: projectId }).then(setSkills).catch(() => setSkills(null)) }, [projectId])
  useEffect(() => { loadSkills() }, [loadSkills])
  // The shared model catalog + which providers this project is connected to — the
  // same two calls HarnessSection makes, so "what can this project run" cannot
  // drift between the harness editor and the workflow builder. A failed load
  // leaves models [] (picker shows the stored id) and connectedProviders
  // undefined (don't filter) — never a blank or a wrongly-disabled control.
  useEffect(() => {
    let active = true
    devtoolsService.listHarnesses(projectId)
      .then(d => { if (active) { setModels(d.models); setAgentRuntimes(d.agent_runtimes) } }).catch(() => {})
    devtoolsService.getCredentialStatus(projectId)
      .then(s => { if (active) setConnectedProviders(connectedProvidersFrom(s)) }).catch(() => {})
    return () => { active = false }
  }, [projectId])
  // Connecting a provider from the agent node's model picker. onConnected pushes the
  // refreshed status back into connectedProviders, so the model you came for is
  // selectable in the picker that reopens — not after a page reload.
  const connectProvider = useConnectProvider({
    projectId,
    onConnected: s => setConnectedProviders(connectedProvidersFrom(s)),
  })
  const [connections, setConnections] = useState<Conn[]>([])
  // Three states, not two: the inspector's Sources field must not say "no sources
  // connected yet" while the answer is still in flight, nor after the request failed —
  // an empty list used to mean all three.
  const [connectionsStatus, setConnectionsStatus] = useState<ConnectionsStatus>('loading')
  useEffect(() => {
    let alive = true
    setConnectionsStatus('loading')
    connectionService.list(projectId)
      .then(rows => { if (alive) { setConnections(rows); setConnectionsStatus('ready') } })
      .catch(() => { if (alive) { setConnections([]); setConnectionsStatus('failed') } })
    return () => { alive = false }
  }, [projectId])
  // which integrations the engine can actually run — drives the palette's "soon" tags
  const [liveIntegrations, setLiveIntegrations] = useState<Set<string>>(new Set())
  // What a new/blank agent node pre-fills its required model with. Resolved by the
  // SERVER for this project (the same functions the engine calls at run time), so the
  // builder never re-implements role→tier→provider routing here and a Codex-pinned
  // project pre-fills its own vendor's flagship.
  const [agentPrefill, setAgentPrefill] = useState<{ base: string; review: string }>({ base: '', review: '' })
  // Served, never declared here — an older backend that omits them leaves this empty and
  // the canvas offers no tools at all, which is the safe direction to be wrong in.
  const [tools, setTools] = useState<ToolRow[]>([])
  useEffect(() => {
    workflowService.getRegistry(projectId).then(r => {
      const s = new Set<string>();
      [...r.triggers, ...r.sources, ...r.queries, ...r.actions].forEach(c => s.add(c.integration))
      setLiveIntegrations(s)
      setAgentPrefill({ base: r.agent_default_model ?? '', review: r.agent_review_model ?? '' })
      setTools(r.tools ?? [])
    }).catch(() => {})
  }, [projectId])

  const { addStep, applyPatch, closePal, del, loadTemplate, tidy, stampDefault } = graphEdits({
    nodes, edges, setNodes, setEdges, setSelId, setTmpl, setPal, pendingEdge,
    setPendingEdge, pendingFrom, setPendingFrom, models, agentPrefill,
    // WHAT HAPPENED, in the one place a copy can be checked. Five steps arriving silently
    // is the same event as five steps arriving wrong: the counts are how a reader learns
    // that the trigger was dropped, that the ids were prefixed, and — the one that matters
    // — that no link was left unresolved.
    onStamped: r => setNotice(
      `Copied ${r.copied} step${r.copied === 1 ? '' : 's'} from ${r.stamp.split('@')[0]}`
      + ` · dropped its trigger “${r.droppedTrigger}”`
      + ` · ids prefixed ${r.prefix}`
      + ` · ${r.bindings + r.triggerBindings} link${r.bindings + r.triggerBindings === 1 ? '' : 's'} rewritten`
      + (r.unresolved.length
        ? ` · ${r.unresolved.length} link${r.unresolved.length === 1 ? '' : 's'} could not be remapped and will show as unresolved`
        : ' · none left unresolved'),
    ),
  })
  // The defaults whose steps can be copied in — never this workflow itself, which would
  // offer somebody the chance to stamp a graph into itself.
  const stampSources = useMemo(
    () => allDefs
      .filter(d => d.kind === 'default' && d.id !== def?.id && (d.nodes || []).length > 1)
      .map(d => ({ id: d.id, name: d.name, steps: (d.nodes || []).length })),
    [allDefs, def?.id],
  )
  const onStamp = (id: number) => {
    const found = allDefs.find(d => d.id === id)
    if (found) stampDefault(found)
  }
  const onConnect = useOnConnect(setEdges)
  // A step may fan out to many steps and fan in from many, so the only connections
  // worth refusing are the two that mean nothing: a step wired to itself, and the
  // same link drawn twice.
  const droppedOnPane = useRef(false)
  const isValidConnection = useCallback((c: Connection | Edge) => {
    if (!c.source || !c.target || c.source === c.target) return false
    return !edges.some(e => e.source === c.source && e.target === c.target
      && (e.sourceHandle ?? null) === (c.sourceHandle ?? null))
  }, [edges])
  const insertOnEdge = useCallback<InsertFn>((e, pos) => {
    setPendingEdge(e); setPendingFrom(null); setPalQ('')
    setPal({ x: Math.min(pos.x - 120, window.innerWidth - 270), y: Math.min(pos.y + 8, window.innerHeight - 460) })
  }, [])
  const addFromNode = useCallback<AddFn>((sourceId, pos, opt) => {
    setPendingFrom({ source: sourceId, opt }); setPendingEdge(null); setPalQ('')
    setPal({ x: Math.min(pos.x + 6, window.innerWidth - 270), y: Math.min(pos.y + 8, window.innerHeight - 460) })
  }, [])
  // Let go over empty canvas and the step palette opens already wired to where you
  // started — the same gesture as the + button, without hunting for the button.
  const onConnectEnd = useCallback((ev: MouseEvent | TouchEvent, st: FinalConnectionState) => {
    if (!('fromNode' in st) || !st.fromNode || st.toNode) return
    const pt = 'changedTouches' in ev ? ev.changedTouches[0] : ev
    // React Flow reports the same mouseup as a pane click, and onPaneClick closes
    // the palette — so the palette this opens would shut in the same tick. Consume
    // exactly that one click.
    droppedOnPane.current = true
    addFromNode(st.fromNode.id, { x: pt.clientX, y: pt.clientY }, st.fromHandle?.id ?? undefined)
  }, [addFromNode])
  const runStatus = useMemo<Record<string, string>>(() => {
    const m: Record<string, string> = {}
    activeRun?.node_runs.forEach(nr => { m[nr.node_id] = nr.status })
    return m
  }, [activeRun])
  const problems = useMemo(() => linkProblems(nodes, edges, skills), [nodes, edges, skills])
  const problemCount = useMemo(
    () => Object.values(problems).reduce((n, xs) => n + xs.length, 0), [problems])
  // draw the shaded loop band(s) behind the real nodes (derived, never persisted)
  const displayNodes = useMemo(
    () => [...loopBands(nodes, edges),
           ...nodes.map(n => (problems[n.id]
             ? { ...n, data: { ...n.data, problems: problems[n.id] } } : n))],
    [nodes, edges, problems])
  // Arrowheads (derived, never persisted). Without them a line between two steps
  // says they are related but not which way it runs — and a link drawn backwards
  // looked identical to a second copy of the forward one.
  const displayEdges = useMemo(() => edges.map(e => {
    const fail = edgeBranch(e) === 'failure'
    const color = e.id === selEdgeId ? cp.accent : fail ? cp.dangerText : cp.handle
    return { ...e, markerEnd: { type: MarkerType.ArrowClosed, width: 18, height: 18, color } }
  }), [edges, selEdgeId, cp])
  // Delete / Backspace removes the selected node (bridging the gap) or edge —
  // unless you're typing in a field. A ref keeps del() fresh without re-binding.
  const delRef = useRef(del); delRef.current = del
  useEffect(() => {
    if (readOnly) return // a view-only canvas has nothing to delete
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Delete' && e.key !== 'Backspace') return
      const el = document.activeElement as HTMLElement | null
      const tag = el?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el?.isContentEditable) return
      if (selId) { e.preventDefault(); delRef.current(selId) }
      else if (selEdgeId) { e.preventDefault(); setEdges(es => es.filter(x => x.id !== selEdgeId)); setSelEdgeId(null) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selId, selEdgeId, setEdges, readOnly])
  // A parallel copy: same step, same inputs, same outputs — which is exactly what a
  // fourth review lens is. Placed directly under the original, nudged clear like any
  // other add, so duplicating never re-arranges the graph either (R164).
  const duplicate = duplicateNode({ nodes, edges, setNodes, setEdges, setSelId })
  const addCtxVal = useMemo<AddCtxVal>(() => ({
    add: addFromNode,
    hasOut: (id: string, handle?: string) => edges.some(e => e.source === id && (handle ? edgeBranch(e) === handle : true)),
    dup: duplicate,
    del,
    readOnly,
  }), [addFromNode, edges, nodes, readOnly])   // duplicate/del close over the same nodes+edges

  // "▶ Run" asks for the PR number first (anchored popover) whenever the run needs
  // one. The rule itself lives in workflowNeedsPr — shared with the listing row's
  // ▶ Run so the two can never disagree about what a workflow needs.
  const trigNode = nodes.find(n => n.data.kind === 'trigger')
  const runInputs = useMemo(() => declaredInputs(nodes.map(toWfNode)), [nodes])
  const asksPrOnRun = runInputs.length > 0
  const [runPop, setRunPop] = useState<{ x: number; y: number } | null>(null)
  const runBtnRef = useRef<HTMLButtonElement>(null)
  const closeRunPop = useCallback(() => {
    setRunPop(p => { if (p) runBtnRef.current?.focus(); return null })
  }, [])
  const { approveRun, persist, runNow, stopRun } = builderActions({
    projectId, name, nodes, edges, activeRun, setActiveRun, setRunning, setStopping,
    setSaving, setNotice, setSelId, setSelEdgeId, setBuilderView, defIdRef, activeRef,
    refreshActiveRun, closeRunPop, onExit, onDefsRefresh,
  })
  const onRunClick = (e: ReactMouseEvent) => {
    if (!asksPrOnRun) { runNow(); return }
    e.stopPropagation()
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    setRunPop({ x: Math.min(r.left, window.innerWidth - 274), y: Math.min(r.bottom + 8, window.innerHeight - 200) })
  }


  const selNode = nodes.find(n => n.id === selId) ?? null
  const selStep = selNode ? { id: selNode.id, type: selNode.data.kind, ic: selNode.data.ic, label: selNode.data.label, sub: selNode.data.sub, cfg: selNode.data.cfg } : null
  const upstreamRefs = useMemo(() => upstreamRefsFor(selId ?? undefined, nodes, edges, skills), [selId, nodes, edges, skills])
  const repeatTargets = useMemo(() => repeatTargetsFor(selId ?? undefined, nodes, edges, skills), [selId, nodes, edges, skills])
  // Who feeds the selected step. With two or more the engine hands over a bundle keyed
  // by step (R155) — not obvious from the canvas, which is the only reason to say it.
  const cost = useMemo(() => runCost(nodes, edges, loadedSkills), [nodes, edges, loadedSkills])
  const feeders = useMemo(() => edges.filter(e => e.target === selId)
    .map(e => nodes.find(n => n.id === e.source)?.data.label)
    .filter((l): l is string => !!l), [selId, nodes, edges])
  const openPalette = (e: ReactMouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    setPendingEdge(null); setPalQ('')
    setPal({ x: Math.min(r.left, window.innerWidth - 270), y: Math.min(r.bottom + 8, window.innerHeight - 460) })
  }

  return renderBuilder({
    readOnly, pointer, displayName,
    cp, projectId, isLocal, onExit, onDefsRefresh, nodes, edges, displayNodes,
    displayEdges, onNodesChange, onEdgesChange, onConnect, onConnectEnd,
    isValidConnection, droppedOnPane, name, setName, tmpl, loadTemplate, openPalette,
    tidy, builderView, setBuilderView, notice, problems, problemCount, cost, runBtnRef,
    running, onRunClick, saving, persist, defIdRef, activeRun, openRun,
    addCtxVal, insertOnEdge, runStatus, selId, setSelId, setSelEdgeId, selStep, skills,
    connections, connectionsStatus, projectRepo, upstreamRefs, repeatTargets, feeders, tools, models, agentRuntimes, connectedProviders,
    connectProvider, agentPrefill, applyPatch, del, pal, palQ, setPalQ, closePal,
    addStep, stampSources, onStamp, liveIntegrations, runPop, runInputs, trigNode, runNow, closeRunPop,
    skillsModal, setSkillsModal, loadSkills, runRefreshing, refreshActiveRun, approveRun,
    stopping, stopRun, dockNodeId, selectDockNode, editStep, closeRun,
  })
}

// The module's export surface is unchanged: what moved into builderGraph comes back
// out of it, so `import { WorkflowBuilder } from './WorkflowBuilder'` and every other
// name a caller could already reach still resolve here.
export { WorkflowBuilder }
export {
  EID, SEQ, buildTemplate, edge, flowFromDef, flowToPayload, mkNode, namedNode, nid,
  presetNode, toWfNode, triggerNode,
} from './builderGraph'
