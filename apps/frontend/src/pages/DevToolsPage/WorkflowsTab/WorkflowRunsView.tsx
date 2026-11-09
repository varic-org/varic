import { useRef, useState, useEffect, useCallback } from 'react'
import { Box, Flex, Text } from '../../../design-system'
import { workflowService } from '../../../services/workflowService'
import type { WorkflowDef, WorkflowRunRow } from '../../../services/workflowService'
import { useCanvasPalette, MONO } from './workflowCanvas'
import { relTime, durationOf, statusLabel, isLiveStatus } from './workflowFormat'
import { RefreshButton } from './WorkflowRunPopovers'

// =============================================================================
//  Tab router: list ⇄ builder
// =============================================================================
type View = { mode: 'list' } | { mode: 'builder'; def?: WorkflowDef; initialView?: 'build' | 'runs'; initialRunId?: number }

// =============================================================================
//  Builder (React Flow canvas)
// =============================================================================
// R10: per-workflow Runs list inside the builder — click a run to reopen its RunPanel.
function WorkflowRunsView({ projectId, defId, pointer = false, activeRunId, onOpenRun, onDefsRefresh }: {
  projectId: number; defId?: number
  /** The built-in "Extension builds" workflow — its machine-parks read "Waiting for
   *  runner" and its empty state doesn't point at a ▶ Run it doesn't have. */
  pointer?: boolean
  activeRunId?: number | null; onOpenRun: (id: number) => void
  onDefsRefresh: () => void
}) {
  const pal = useCanvasPalette()
  const [runs, setRuns] = useState<WorkflowRunRow[] | null>(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => {
    if (defId == null) { setRuns([]); return }
    setBusy(true)
    workflowService.listRuns(projectId, { definitionId: defId })
      .then(setRuns).catch(() => setRuns([])).finally(() => setBusy(false))
  }, [projectId, defId])
  useEffect(() => { load() }, [load])
  // auto-poll while any listed run is still live; stop the moment all settle
  const hasLive = (runs ?? []).some(r => isLiveStatus(r.status))
  useEffect(() => {
    if (!hasLive) return
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [hasLive, load])
  // once every listed run settles, sync the listing chip/tally/dots
  const wasLiveRef = useRef(false)
  useEffect(() => {
    if (hasLive) { wasLiveRef.current = true; return }
    if (wasLiveRef.current) { wasLiveRef.current = false; onDefsRefresh() }
  }, [hasLive, onDefsRefresh])
  return (
    <Box h="100%" overflow="auto" bg="bg.canvas" layerStyle="ground" color="fg.default" p="18px 22px">
      <Flex align="center" gap="6px" mb="12px">
        <Text fontSize="11px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">PAST RUNS{runs ? ` · ${runs.length}` : ''}</Text>
        <RefreshButton busy={busy} label='Refresh runs' onClick={() => { load(); onDefsRefresh() }} />
      </Flex>
      {defId == null ? (
        <Text fontSize="13px" color="fg.muted">Save the workflow and run it to see run history here.</Text>
      ) : runs == null ? (
        <Text fontSize="13px" color="fg.muted">Loading…</Text>
      ) : runs.length === 0 ? (
        <Text fontSize="13px" color="fg.muted">{pointer ? 'No runs yet — builds sent from the extension land here.' : 'No runs yet. Hit ▶ Run to start one.'}</Text>
      ) : (
        <Box border="1px solid" borderColor="border.default" borderRadius="12px" overflow="hidden" bg="bg.surface" style={{ maxWidth: '780px' }}>
          {runs.map((r, i) => (
            <Flex key={r.id} align="center" gap="14px" px="18px" py="13px" cursor="pointer"
              borderTop={i ? '1px solid' : undefined} borderColor="border.subtle"
              bg={activeRunId === r.id ? 'bg.hover' : undefined} _hover={{ bg: 'bg.hover' }} onClick={() => onOpenRun(r.id)}>
              <Text fontFamily={MONO} fontSize="13px" color="fg.muted" w="46px" flexShrink={0}>#{r.id}</Text>
              {/* 150px, not 120: "Waiting to start" (the Pointer's machine-park
                  label) needs the room — same widening as the listing drawer. */}
              <Flex align="center" gap="7px" w="150px" flexShrink={0}>
                <Box w="9px" h="9px" borderRadius="50%" style={{ background: pal.runStatusColor[r.status] ?? pal.muted }} />
                <Text fontSize="13px" fontWeight={700} style={{ color: pal.runStatusColor[r.status] ?? pal.muted }}>{statusLabel(r.status, { pointer })}</Text>
              </Flex>
              <Text fontSize="12px" color="fg.muted" flex="1" minW="0" fontFamily={MONO} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={r.reason || r.error || undefined}>
                {r.reason ? r.reason.slice(0, 80) : r.error ? r.error.slice(0, 80) : ''}
              </Text>
              <Text fontSize="12px" color="fg.muted" flexShrink={0}>{durationOf(r.started_at, r.completed_at)}</Text>
              <Text fontSize="12px" color="fg.muted" flexShrink={0}>{relTime(r.completed_at ?? r.started_at)}</Text>
            </Flex>
          ))}
        </Box>
      )}
    </Box>
  )
}

export { WorkflowRunsView }
export type { View }
