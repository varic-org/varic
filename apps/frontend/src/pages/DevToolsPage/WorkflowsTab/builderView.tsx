// The builder's element tree: topbar, canvas (or the Runs view), inspector rail and
// the four overlays.
//
// A plain FUNCTION returning the very tree the single-file version built inline — NOT
// a component — so React reconciles it exactly as before and no new boundary appears
// between the builder and the live canvas underneath it. The body is the pre-split
// code, unchanged.

import type { Dispatch, MutableRefObject, RefObject, SetStateAction } from 'react'
import type { MouseEvent as ReactMouseEvent } from 'react'
import { ReactFlow, Background, Controls, MiniMap } from '@xyflow/react'
import type {
  Connection, Edge, FinalConnectionState, Node, OnEdgesChange, OnNodesChange,
} from '@xyflow/react'
import { Box, Flex, Text } from '../../../design-system'
import { Button, Input, Select } from '@varic/ui'
import type { ReviewVerdict, ToolRow, WorkflowRunDetail } from '../../../services/workflowService'
import type { Skill } from '../../../services/skillService'
import type { Connection as Conn } from '../../../services/connectionService'
import type { HarnessModel } from '../../../services/devtoolsService'
import type { useConnectProvider } from '../../../components/ConnectProvider'
import { SkillsModal } from '../SkillsTab/SkillsManager'
import type { CanvasPalette, StageData, StageNodeT } from './workflowCanvas'
import type { RunInput } from './workflowRunInputs'
import { RunInputsPopover } from './WorkflowRunPopovers'
import { RunPanel, panelWidth } from './WorkflowRunPanel'
import { NodeLogDock } from './NodeLogDock'
import type { RefOpt, runCost } from './workflowShapes'
import { edgeTypes } from './InsertEdge'
import { Inspector } from './Inspector'
import type { ConnectionsStatus } from './sourcesMode'
import { Palette } from './Palette'
import { WorkflowRunsView } from './WorkflowRunsView'
import { agentPrefillFor } from './agentPrefill'
import { AddCtx, InsertCtx, RunStatusCtx } from './context'
import type { AddCtxVal, InsertFn } from './context'
import type { NodeStep } from './inspectorMeta'
import { nodeTypes } from './nodes'

interface BuilderView {
  /** View-only (the built-in Pointer): name is static text, template/add/tidy and
   *  Run/Save/Activate are ABSENT, the inspector cannot apply or delete, and a
   *  "Built-in" caption says why. */
  readOnly: boolean
  /** This IS the built-in "Extension builds" workflow — drives the words (display
   *  name, "Waiting for runner" run labels), not the chrome. */
  pointer: boolean
  displayName: string
  cp: CanvasPalette
  projectId: number
  isLocal: boolean
  onExit: () => void
  onDefsRefresh: () => void
  nodes: StageNodeT[]
  edges: Edge[]
  displayNodes: (Node | StageNodeT)[]
  displayEdges: Edge[]
  onNodesChange: OnNodesChange<StageNodeT>
  onEdgesChange: OnEdgesChange<Edge>
  onConnect: (c: Connection) => void
  onConnectEnd: (ev: MouseEvent | TouchEvent, st: FinalConnectionState) => void
  isValidConnection: (c: Connection | Edge) => boolean
  droppedOnPane: MutableRefObject<boolean>
  name: string
  setName: Dispatch<SetStateAction<string>>
  tmpl: string
  loadTemplate: (which: string) => void
  openPalette: (e: ReactMouseEvent) => void
  tidy: () => void
  builderView: 'build' | 'runs'
  setBuilderView: Dispatch<SetStateAction<'build' | 'runs'>>
  notice: string
  problems: Record<string, string[]>
  problemCount: number
  cost: ReturnType<typeof runCost>
  runBtnRef: RefObject<HTMLButtonElement>
  running: boolean
  onRunClick: (e: ReactMouseEvent) => void
  saving: boolean
  persist: (active: boolean, stay: boolean) => Promise<void>
  defIdRef: MutableRefObject<number | undefined>
  activeRun: WorkflowRunDetail | null
  openRun: (id: number) => void
  addCtxVal: AddCtxVal
  insertOnEdge: InsertFn
  runStatus: Record<string, string>
  selId: string | null
  setSelId: Dispatch<SetStateAction<string | null>>
  setSelEdgeId: Dispatch<SetStateAction<string | null>>
  selStep: NodeStep | null
  skills: Skill[]
  connections: Conn[]
  /** The project's repo (`Project.github_repo`); '' while unknown. */
  projectRepo: string
  connectionsStatus: ConnectionsStatus
  upstreamRefs: RefOpt[]
  repeatTargets: RefOpt[]
  feeders: string[]
  tools: ToolRow[]
  models: HarnessModel[]
  agentRuntimes: string[] | undefined
  connectedProviders: string[] | undefined
  connectProvider: ReturnType<typeof useConnectProvider>
  agentPrefill: { base: string; review: string }
  applyPatch: (id: string, patch: { label?: string; sub?: string; cfg?: Record<string, string> }) => void
  del: (id: string) => void
  pal: { x: number; y: number } | null
  palQ: string
  setPalQ: Dispatch<SetStateAction<string>>
  closePal: () => void
  addStep: (key: string) => void
  stampSources: { id: number; name: string; steps: number }[]
  onStamp: (id: number) => void
  liveIntegrations: Set<string>
  runPop: { x: number; y: number } | null
  runInputs: RunInput[]
  trigNode: StageNodeT | undefined
  runNow: (triggerPayload?: Record<string, unknown>) => Promise<void>
  closeRunPop: () => void
  skillsModal: boolean
  setSkillsModal: Dispatch<SetStateAction<boolean>>
  loadSkills: () => void
  runRefreshing: boolean
  refreshActiveRun: () => void
  approveRun: (indices: number[], verdict?: ReviewVerdict) => Promise<void>
  stopping: boolean
  stopRun: () => Promise<void>
  /** The step whose log the bottom dock shows, while a run is open (R335). */
  dockNodeId: string | null
  selectDockNode: (id: string | null) => void
  /** `Edit step` — the one way back from a run to the Inspector. */
  editStep: (id: string) => void
  closeRun: () => void
}

function renderBuilder({
  readOnly, pointer, displayName,
  cp, projectId, isLocal, onExit, onDefsRefresh, nodes, edges, displayNodes,
  displayEdges, onNodesChange, onEdgesChange, onConnect, onConnectEnd,
  isValidConnection, droppedOnPane, name, setName, tmpl, loadTemplate, openPalette,
  tidy, builderView, setBuilderView, notice, problems, problemCount, cost, runBtnRef,
  running, onRunClick, saving, persist, defIdRef, activeRun, openRun,
  addCtxVal, insertOnEdge, runStatus, selId, setSelId, setSelEdgeId, selStep, skills,
  connections, connectionsStatus, projectRepo, upstreamRefs, repeatTargets, feeders, tools, models, agentRuntimes, connectedProviders,
  connectProvider, agentPrefill, applyPatch, del, pal, palQ, setPalQ, closePal, addStep,
  stampSources, onStamp,
  liveIntegrations, runPop, runInputs, trigNode, runNow, closeRunPop, skillsModal,
  setSkillsModal, loadSkills, runRefreshing, refreshActiveRun, approveRun, stopping,
  stopRun, dockNodeId, selectDockNode, editStep, closeRun,
}: BuilderView) {
  return (
    <Flex h="100%" overflow="hidden" fontSize="14px" color="fg.default"
      onClick={() => {
        // Letting go of a connection over empty canvas ALSO arrives here as a click,
        // and it just opened the palette on purpose. Consume exactly that one.
        if (droppedOnPane.current) { droppedOnPane.current = false; return }
        closePal(); closeRunPop()
      }}>
      <Flex direction="column" flex="1" minW="0">
        {/* topbar */}
        <Flex align="center" gap="10px" px="20px" py="10px" bg="bg.surface" borderBottom="1px solid" borderColor="border.default" flexShrink={0}>
          <Button variant="plain" fontSize="13px" px="0" h="auto" color="accent.solid" onClick={onExit}>← Workflows</Button>
          {readOnly ? (
            // Static text, not a disabled input: view-only means the name is a fact here,
            // and the caption (before the canvas in DOM order) says why nothing edits.
            <>
              <Text fontWeight={700} fontSize="14px" whiteSpace="nowrap">{displayName}</Text>
              <Text fontSize="12px" color="fg.muted" whiteSpace="nowrap">Built-in — this workflow ships with Varic and can&apos;t be edited.</Text>
            </>
          ) : (
            <>
              <Input value={name} onChange={e => setName(e.target.value)} aria-label="Workflow name" w="200px" fontWeight={700} fontSize="14px" />
              <Select value={tmpl} onChange={e => loadTemplate(e.target.value)} aria-label="Template" w="200px" fontSize="12.5px" fontWeight={600}>
                <option value="">Start from a template…</option>
                <option value="pr">Review others&apos; PRs</option>
                <option value="fix">Fix PR comments</option>
                <option value="pointer">Varic Pointer · marked-up page → PR</option>
              </Select>
              <Button variant="outline" fontSize="12px" px="10px" py="6px" h="auto" onClick={e => { e.stopPropagation(); openPalette(e) }}>＋ Add step</Button>
              <Button variant="plain" fontSize="12px" px="6px" py="6px" h="auto" color="fg.muted" onClick={tidy} title="Auto-arrange">⤧ Tidy</Button>
            </>
          )}
          {/* R10: Build | Runs segmented toggle (mirrors the streams Chat|Board control) */}
          <Flex bg="bg.subtle" border="1px solid" borderColor="border.default" borderRadius="9px" p="2px" gap="2px" ml="4px">
            {(['build', 'runs'] as const).map(v => (
              <Button key={v} variant="plain" fontSize="12.5px" fontWeight={700} px="13px" py="5px" h="auto" borderRadius="7px"
                bg={builderView === v ? 'bg.surface' : 'transparent'} color={builderView === v ? 'accent.solid' : 'fg.muted'}
                onClick={() => setBuilderView(v)}>{v === 'build' ? 'Build' : 'Runs'}</Button>
            ))}
          </Flex>
          <Flex ml="auto" gap="8px" align="center">
            {notice && <Text fontSize="12px" color={notice.startsWith('Could') ? 'danger.solid' : 'success.solid'}>{notice}</Text>}
            {problemCount > 0 && (
              <Text fontSize="11px" fontWeight={700} color="warn"
                title={Object.entries(problems).map(([id, xs]) => `${id}: ${xs.join(' ')}`).join('\n')}>
                ⚠ {problemCount} link{problemCount === 1 ? '' : 's'} won't resolve
              </Text>
            )}
            {cost && (cost.fixed > 0 || cost.repeating.length > 0) && (
              <Text fontSize="11px" color="fg.muted" title={cost.repeating.length
                ? `${cost.repeating.map(r => `${r.label}: once per ${r.over}`).join('; ')} — the item count is decided while the run happens`
                : 'every model-calling step on this graph, once'}>
                ≈{cost.fixed} model call{cost.fixed === 1 ? '' : 's'}
                {cost.repeating.length > 0 && ` + ${cost.repeating.length} × per item`}
              </Text>
            )}
            {/* View-only: Run / Save / Activate are ABSENT, not disabled — the extension
                fires the built-in, and a hidden control needs no tooltip excuse. */}
            {!readOnly && (
              <>
                <Button ref={runBtnRef} variant="outline" color="accent.solid" fontWeight={700} minW="88px"
                  fontSize="12px" px="12px" py="6px" h="auto" loading={running} loadingText="Running" disabled={running}
                  title="Runs the workflow for real — it can post comments and open PRs." onClick={onRunClick}>▶ Run</Button>
                <Button variant="outline" fontSize="12px" px="12px" py="6px" h="auto" loading={saving} disabled={saving} onClick={() => persist(false, true)}>Save draft</Button>
                <Button variant="solid" fontSize="12px" px="12px" py="6px" h="auto" loading={saving} disabled={saving} onClick={() => persist(true, false)}>Activate</Button>
              </>
            )}
          </Flex>
        </Flex>
        {/* canvas — or the Runs view when toggled (R10) */}
        <Box flex="1" minH="0" position="relative">
          {builderView === 'runs' ? (
            <WorkflowRunsView projectId={projectId} defId={defIdRef.current} pointer={pointer} activeRunId={activeRun?.id ?? null} onOpenRun={openRun} onDefsRefresh={onDefsRefresh} />
          ) : (
          <AddCtx.Provider value={addCtxVal}>
            <InsertCtx.Provider value={insertOnEdge}>
              <RunStatusCtx.Provider value={runStatus}>
              <ReactFlow
                nodes={displayNodes as unknown as StageNodeT[]} edges={displayEdges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
                onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect}
                onConnectEnd={onConnectEnd} isValidConnection={isValidConnection} connectionRadius={38}
                onNodeClick={(_, n) => {
                  // The right panel owns the run, the bottom dock owns one step: while a run is
                  // open a click shows what the step DID, never its settings (R335).
                  if (activeRun) { selectDockNode(n.id); return }
                  setSelId(n.id); setSelEdgeId(null)
                }}
                onEdgeClick={(_, e) => { setSelEdgeId(e.id); setSelId(null) }}
                onPaneClick={() => { setSelId(null); setSelEdgeId(null) }}
                fitView fitViewOptions={{ maxZoom: 0.9, padding: 0.18 }} minZoom={0.2}
                nodesConnectable={!readOnly} nodesDraggable={!readOnly} connectOnClick={false}
                snapToGrid snapGrid={[16, 16]} deleteKeyCode={null}
                proOptions={{ hideAttribution: true }} defaultEdgeOptions={{ type: 'insertable' }}>
                <Background color={cp.bgDots} gap={22} />
                <Controls />
                <MiniMap pannable zoomable nodeColor={n => cp.typeStyle[(n.data as StageData)?.kind]?.text ?? cp.muted}
                  maskColor={cp.maskColor} style={cp.dark ? { background: cp.surface } : undefined} />
              </ReactFlow>
              </RunStatusCtx.Provider>
            </InsertCtx.Provider>
          </AddCtx.Provider>
          )}
          {activeRun && (
            <NodeLogDock run={activeRun} nodeId={dockNodeId} nodes={nodes} edges={edges} projectId={projectId}
              rightInset={panelWidth(activeRun)} onClose={() => selectDockNode(null)} onCloseRun={closeRun} onEditStep={editStep} />
          )}
        </Box>
      </Flex>

      {/* inspector — never beside an open run: `Edit step` in the dock is the way back */}
      {selStep && !activeRun && (
        <Box w="328px" flexShrink={0} bg={cp.surface} borderLeft={`1px solid ${cp.border}`} overflow="auto" scrollPaddingBottom="64px">
          <Inspector step={selStep} problems={selId ? problems[selId] : undefined} readOnly={readOnly}
            skills={skills} connections={connections} connectionsStatus={connectionsStatus} projectRepo={projectRepo} projectId={projectId} refs={upstreamRefs} repeatTargets={repeatTargets} feeders={feeders} tools={tools}
            models={models} agentRuntimes={agentRuntimes} connectedProviders={connectedProviders} isLocal={isLocal} connect={connectProvider}
            agentPrefill={selId ? agentPrefillFor(selId, nodes, edges, agentPrefill) : ''}
            onManageSkills={() => setSkillsModal(true)} onClose={() => setSelId(null)} onApply={applyPatch} onDelete={del} />
        </Box>
      )}

      {pal && <Palette x={pal.x} y={pal.y} q={palQ} onQ={setPalQ} onPick={addStep}
        stamps={stampSources} onStamp={onStamp} live={liveIntegrations} />}
      {runPop && <RunInputsPopover x={runPop.x} y={runPop.y} busy={running} label={`Run ${name}`} inputs={runInputs}
        connRepo={projectRepo}
        initial={trigNode?.data.cfg?.pr ? { pr_number: trigNode.data.cfg.pr } : undefined}
        onSubmit={payload => runNow(payload)} onClose={closeRunPop} />}
      <SkillsModal projectId={projectId} open={skillsModal} onClose={() => { setSkillsModal(false); loadSkills() }} />
      {connectProvider.dialog}
      {activeRun && (
        <RunPanel run={activeRun} nodes={nodes} busy={running} notice={notice} refreshing={runRefreshing} onRefresh={refreshActiveRun} onApprove={approveRun}
          stopping={stopping} onStop={stopRun} selectedNodeId={dockNodeId} onSelect={selectDockNode}
          onClose={closeRun} />
      )}
    </Flex>
  )
}

export { renderBuilder }
export type { BuilderView }
