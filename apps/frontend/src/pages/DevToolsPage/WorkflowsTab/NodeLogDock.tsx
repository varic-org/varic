/** The bottom dock — one step's log while a run is open (R335). The shell lifts
 *  DebugDrawer.tsx (resize by pointer and ↑/↓, collapsed bar, Esc), the tail lifts
 *  DebugBody.tsx (pinned to the bottom, `↓ N new lines` while unpinned). The rules it
 *  applies — the poll, follow/pin, the Esc chain, the remembered height — are the pure
 *  functions in nodeLogRules.ts; the words are nodeLogRows.ts. Both are tested there.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Edge } from '@xyflow/react'
import { Box, Button, Flex, Skeleton, Text } from '@varic/ui'
import type { WorkflowRunDetail } from '../../../services/workflowService'
import type { StageNodeT } from './workflowCanvas'
import { useCanvasPalette, MONO } from './workflowCanvas'
import { emptyState, logLines, waitsOn } from './nodeLogRows'
import {
  DOCK_COLLAPSED_H, DOCK_KEY_STEP, FOLLOW_INITIAL, clampHeight, escNext, followReduce, newLinesLabel,
  restoreHeight, saveHeight,
} from './nodeLogRules'
import type { FollowAction } from './nodeLogRules'
import { useNodeTrace } from './useNodeTrace'
import { isHidden } from '../../../utils/connectionAccess'
import { NodeLogHeader } from './NodeLogHeader'
import { NodeLogRow } from './NodeLogRow'

const NO_MOTION = { '@media (prefers-reduced-motion: reduce)': { animation: 'none' } }
/** Steps whose dock is a sentence, not a log: their story is in the run panel (mock). */
const NO_TRACE_TYPES = new Set(['trigger', 'gate'])

const storage = () => { try { return window.localStorage } catch { return undefined } }

interface DockProps {
  run: WorkflowRunDetail
  nodeId: string | null
  nodes: StageNodeT[]
  edges: Edge[]
  projectId: number
  /** The run panel's width — the dock ends where the panel starts. */
  rightInset: number
  onClose: () => void
  onCloseRun: () => void
  onEditStep: (nodeId: string) => void
}

/** Mounted whenever a run is open, even with no step selected: the Esc chain's last link
 *  (no dock → close the run) has to be listening when there is nothing to draw. */
export function NodeLogDock(props: DockProps) {
  const { nodeId, onClose, onCloseRun } = props
  // Collapsed is remembered PER STEP: selecting another step always opens it expanded (the
  // mock's select()), which this encodes without an effect that resets state.
  const [collapsedFor, setCollapsedFor] = useState<string | null>(null)
  const collapsed = nodeId != null && collapsedFor === nodeId
  const [height, setHeightState] = useState(() => restoreHeight(storage()))
  const heightRef = useRef(height)
  const setHeight = useCallback((px: number) => { heightRef.current = px; setHeightState(px) }, [])
  const commitHeight = useCallback(() => saveHeight(storage(), heightRef.current), [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      const el = document.activeElement as HTMLElement | null
      const tag = el?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el?.isContentEditable) return
      const next = escNext({ open: nodeId != null, collapsed })
      if (next === 'collapse') setCollapsedFor(nodeId)
      else if (next === 'close') onClose()
      else onCloseRun()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [nodeId, collapsed, onClose, onCloseRun])

  if (nodeId == null) return null
  return (
    <DockShell key={nodeId} {...props} nodeId={nodeId} collapsed={collapsed}
      onToggle={() => setCollapsedFor(collapsed ? null : nodeId)}
      height={height} setHeight={setHeight} commitHeight={commitHeight} />
  )
}

/** Keyed on the step, so follow state and the scroll position start fresh per step. */
function DockShell({ run, nodeId, nodes, edges, projectId, rightInset, collapsed, onToggle, height, setHeight, commitHeight, onClose, onEditStep }:
  Omit<DockProps, 'nodeId'> & { nodeId: string; collapsed: boolean; onToggle: () => void; height: number; setHeight: (px: number) => void; commitHeight: () => void }) {
  const pal = useCanvasPalette()
  const nr = run.node_runs.find(x => x.node_id === nodeId)
  const node = nodes.find(n => n.id === nodeId)
  const label = node?.data.label ?? nodeId
  const nodeType = node?.data.kind ?? nr?.node_type ?? ''
  const waits = waitsOn(nodeId, edges, id => nodes.find(n => n.id === id)?.data.label ?? id)
  // A step with nothing to fetch: not reached, skipped, or a kind whose dock is a sentence.
  const structural = !nr || nr.status === 'pending' || nr.status === 'skipped' || NO_TRACE_TYPES.has(nr.node_type) || isHidden(nr)
  const live = nr?.status === 'running'
  const { events, loading, error } = useNodeTrace(run.id, nodeId, { open: !collapsed && !structural, live, projectId })
  const lines = useMemo(() => logLines(events, { live }), [events, live])

  // ─── follow / pin (DebugBody's rule) ───
  const bodyRef = useRef<HTMLDivElement>(null)
  const [follow, setFollow] = useState(FOLLOW_INITIAL)
  const followRef = useRef(follow)
  followRef.current = follow
  const dispatch = (a: FollowAction) => setFollow(s => followReduce(s, a))
  const seenRef = useRef(0)
  useEffect(() => {
    const el = bodyRef.current
    const arrived = events.length - seenRef.current
    seenRef.current = events.length
    if (!el) return
    if (followRef.current.following) el.scrollTop = el.scrollHeight
    else if (arrived > 0) dispatch({ type: 'arrived', n: arrived })
  }, [events.length])
  const onScroll = () => {
    const el = bodyRef.current
    if (el) dispatch({ type: 'scroll', fromBottom: el.scrollHeight - el.scrollTop - el.clientHeight })
  }
  const repin = () => {
    const el = bodyRef.current
    if (el) el.scrollTop = el.scrollHeight
    dispatch({ type: 'repin' })
  }

  // ─── resize (DebugDrawer's handle) ───
  const rootRef = useRef<HTMLDivElement>(null)
  const containerH = () => rootRef.current?.parentElement?.clientHeight ?? 0
  const dragRef = useRef<{ y: number; h: number } | null>(null)
  const onPointerDown = (e: React.PointerEvent) => {
    e.preventDefault()
    dragRef.current = { y: e.clientY, h: height }
    e.currentTarget.setPointerCapture(e.pointerId)
    document.body.style.cursor = 'row-resize'
  }
  const onPointerMove = (e: React.PointerEvent) => {
    const d = dragRef.current
    if (d) setHeight(clampHeight(d.h + (d.y - e.clientY), containerH()))
  }
  // Also wired to pointercancel / lostpointercapture, so a lost pointerup cannot leave the
  // cursor stuck or the drag pinned.
  const endResize = () => {
    if (!dragRef.current) return
    dragRef.current = null
    document.body.style.cursor = ''
    commitHeight()
  }
  const onPointerUp = (e: React.PointerEvent) => {
    if (!dragRef.current) return
    e.currentTarget.releasePointerCapture(e.pointerId)
    endResize()
  }
  const onHandleKey = (e: React.KeyboardEvent) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
    e.preventDefault()
    setHeight(clampHeight(height + (e.key === 'ArrowUp' ? DOCK_KEY_STEP : -DOCK_KEY_STEP), containerH()))
    commitHeight()
  }

  // ─── what the body shows ───
  const sentence = structural ? emptyState(nr, [], waits) : null
  let body: React.ReactNode
  if (sentence) body = <Text color={pal.muted} py="10px">{sentence}</Text>
  else if (loading && events.length === 0) body = [60, 80, 45].map(w => <Skeleton key={w} h="12px" w={`${w}%`} my="6px" />)
  else if (error && events.length === 0) body = null // the strip says it; a guess would not
  else {
    const empty = emptyState(nr, events, waits)
    body = empty ? <Text color={pal.muted} py="10px">{empty}</Text> : (
      <>
        {lines.map(l => <NodeLogRow key={l.key} line={l} />)}
        {live && <Text pl="calc(7ch + 8ch + 20px)" color={pal.muted} animation="pulse 1.2s ease-in-out infinite" css={NO_MOTION}>···</Text>}
      </>
    )
  }

  return (
    <Flex ref={rootRef} role="region" aria-label="Step log" direction="column"
      position="absolute" left={0} right={`${rightInset}px`} bottom={0} zIndex={40}
      h={`${collapsed ? DOCK_COLLAPSED_H : height}px`} maxH="80%"
      bg={pal.surface} borderTop={`1px solid ${pal.border}`} boxShadow="0 -6px 20px #1c202710" color={pal.text}>
      {!collapsed && (
        <Box role="separator" aria-orientation="horizontal" aria-label="Resize step log" title="Drag, or ↑/↓" tabIndex={0}
          h="6px" flexShrink={0} cursor="row-resize" bg="transparent"
          _hover={{ bg: pal.border }} _focusVisible={{ bg: pal.accent, outline: 'none' }}
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
          onPointerCancel={endResize} onLostPointerCapture={endResize} onKeyDown={onHandleKey} />
      )}
      <NodeLogHeader nr={nr} label={label} nodeType={nodeType} live={live} following={follow.following}
        collapsed={collapsed} onEdit={() => onEditStep(nodeId)} onToggle={onToggle} onClose={onClose} />
      {!collapsed && (
        <Box position="relative" flex="1" minH={0}>
          <Box ref={bodyRef} onScroll={onScroll} tabIndex={0} h="100%" overflow="auto" px="12px" pt="6px" pb="10px"
            fontFamily={MONO} fontSize="12px" lineHeight="1.55">
            {error && (
              <Box fontSize="12px" fontFamily="body" bg={pal.warnBg} border={`1px solid ${pal.warnBorder}`} borderRadius="6px" px="9px" py="4px" mb="6px">
                Log unavailable · retrying
              </Box>
            )}
            {body}
          </Box>
          {!follow.following && follow.newCount > 0 && (
            <Button variant="solid" size="sm" position="absolute" bottom="12px" left="50%" transform="translateX(-50%)"
              onClick={repin} title="Scroll to the newest line">{newLinesLabel(follow.newCount)}</Button>
          )}
        </Box>
      )}
    </Flex>
  )
}
