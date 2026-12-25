/** The workflows LISTING — one row per definition, its last run, the inline
 *  jump-to-a-run drawer, and the ▶ Run affordance. Split out of WorkflowsTab.tsx.
 */
import { useState, useEffect, useRef, useCallback } from 'react'
import type { MouseEvent as ReactMouseEvent } from 'react'
import { Box, Flex, Text } from '../../../design-system'
import { Button, Heading } from '@varic/ui'
import { Trash2, Workflow } from '@varic/ui/icons'
import { EmptyState } from '../../../design-system/components/EmptyState'
import { IconButton } from '../../../design-system/components/IconButton'
import { ConfirmDialog } from '../../../components/ConfirmDialog'
import { extractError } from '../../../utils/apiError'
import { workflowService } from '../../../services/workflowService'
import type { WorkflowDef, WorkflowRunRow } from '../../../services/workflowService'
import { useCanvasPalette, MONO } from './workflowCanvas'
import { relTime, durationOf, triggerChip, statusLabel, isLiveStatus } from './workflowFormat'
import { declaredInputs } from './workflowRunInputs'
import { RefreshButton, RunInputsPopover, RunConfirmPopover } from './WorkflowRunPopovers'
import { HIDDEN, hiddenSentence, isHidden } from '../../../utils/connectionAccess'

// LAST RUN carries five things (dot, status, #id + age, ✓/✗ counts, the history
// affordance) and needs ~300px to seat them; at 250 it was ~55px short, which is how
// "› history" ended up painting over the HISTORY column's run squares.
// STATUS (the Active/Draft pill) and the actions cluster are separate columns: the
// pill is a fact about the workflow, the buttons are things you do to it, and
// sharing one 200px cell left ▶ Run nowhere to go.
export const GRID_COLS = '1fr 110px 300px 96px 72px 230px'

// R10: inline run-history drawer under a listing row — lazy-loaded on expand.
// It is deliberately NOT a third place to read runs: the Runs view already lists
// them with full detail. This is a SHORTCUT — the last 5, one click from the
// listing straight into the run you want — so it is named for that, every row is
// the click target (not just a 6px "open ↗"), and it ends in the door to the full
// list rather than trying to be it.
export function RecentRunsDrawer({ projectId, def, nonce, running, onOpen, onDefsRefresh }: {
  projectId: number; def: WorkflowDef; nonce: number
  /** This row's own ▶ Run request is still open. */
  running: boolean
  onOpen: (d: WorkflowDef, opts?: { view?: 'build' | 'runs'; runId?: number }) => void
  onDefsRefresh: () => void
}) {
  const pal = useCanvasPalette()
  const [runs, setRuns] = useState<WorkflowRunRow[] | null>(null)
  const [busy, setBusy] = useState(false)
  // `nonce` bumps when the row fires a run AND when that request ends, so an
  // ALREADY-open drawer refetches instead of sitting on the list it loaded on expand.
  const load = useCallback(() => {
    setBusy(true)
    workflowService.listRuns(projectId, { definitionId: def.id, limit: 5 })
      .then(setRuns).catch(() => setRuns([])).finally(() => setBusy(false))
  }, [projectId, def.id, nonce])
  useEffect(() => { load() }, [load])
  // auto-poll while any visible run is still live; stop the moment all settle. `running`
  // too: the fetch on ▶ Run races the request that creates the run's row, and a list read
  // first is empty — nothing live in it, so nothing would ever have asked again.
  const hasLive = (runs ?? []).some(r => isLiveStatus(r.status))
  useEffect(() => {
    if (!hasLive && !running) return
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [hasLive, running, load])
  // once every visible run settles, sync the listing chip/tally/dots
  const wasLiveRef = useRef(false)
  useEffect(() => {
    if (hasLive) { wasLiveRef.current = true; return }
    if (wasLiveRef.current) { wasLiveRef.current = false; onDefsRefresh() }
  }, [hasLive, onDefsRefresh])
  return (
    <Box bg="bg.canvas" px="20px" pb="14px" borderTop="1px solid" borderColor="border.subtle">
      <Flex align="center" gap="6px" mt="10px" mb="2px">
        <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">JUMP TO A RUN</Text>
        <RefreshButton busy={busy} label='Refresh runs' onClick={() => { load(); onDefsRefresh() }} />
      </Flex>
      <Text fontSize="11.5px" color="fg.muted" mb="4px">This workflow&apos;s last 5 runs — click one to open it.</Text>
      {runs == null ? <Text fontSize="12px" color="fg.muted" py="6px">Loading…</Text>
        : runs.length === 0 ? <Text fontSize="12px" color="fg.muted" py="6px">No runs yet — ▶ Run starts one.</Text>
        : runs.map(r => (
          <Flex key={r.id} align="center" gap="12px" px="12px" py="9px" borderRadius="8px" cursor="pointer"
            _hover={{ bg: 'bg.hover' }} title={`Open run #${r.id}`}
            onClick={() => onOpen(def, { view: 'runs', runId: r.id })}>
            <Text fontFamily={MONO} fontSize="12px" color="fg.muted" w="42px" flexShrink={0}>#{r.id}</Text>
            <Flex align="center" gap="6px" flexShrink={0} w="150px">
              <Box w="8px" h="8px" borderRadius="50%" style={{ background: pal.runStatusColor[r.status] ?? pal.muted }} />
              <Text fontSize="12px" fontWeight={700} style={{ color: pal.runStatusColor[r.status] ?? pal.muted }}>{statusLabel(r.status)}</Text>
              {durationOf(r.started_at, r.completed_at) && <Text fontSize="11px" color="fg.muted">· {durationOf(r.started_at, r.completed_at)}</Text>}
            </Flex>
            <Text fontSize="11.5px" color="fg.muted" fontFamily={MONO} flex="1" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={isHidden(r) ? hiddenSentence(r.hidden_by!, 'banner') : r.reason || r.error || undefined}
              aria-label={isHidden(r) ? hiddenSentence(r.hidden_by!, 'banner') : undefined}>
              {isHidden(r) ? HIDDEN.reason : r.reason ? r.reason.slice(0, 70) : r.error ? r.error.slice(0, 70) : ''}
            </Text>
            <Text fontSize="11.5px" color="fg.muted" flexShrink={0}>{relTime(r.completed_at ?? r.started_at)}</Text>
            <Box as="span" fontSize="11.5px" fontWeight={700} color="accent.solid" flexShrink={0}>open ↗</Box>
          </Flex>
        ))}
      <Box as="span" display="inline-block" mt="8px" fontSize="12px" fontWeight={700} color="accent.solid" cursor="pointer"
        onClick={() => onOpen(def, { view: 'runs' })}>See all runs ↗</Box>
    </Box>
  )
}

// height of each run popover shape, so a row near the bottom flips it above the
// button instead of opening it off-screen
export const RUN_POP_H = { pr: 176, confirm: 132 }

export function WorkflowListRow({ def, projectId, first, connRepo, onOpen, onSetActive, onDelete, onDefsRefresh }: {
  def: WorkflowDef; projectId: number; first: boolean; connRepo: string
  onOpen: (d: WorkflowDef, opts?: { view?: 'build' | 'runs'; runId?: number }) => void
  onSetActive: (d: WorkflowDef, active: boolean) => void
  onDelete: (d: WorkflowDef) => void
  onDefsRefresh: () => void
}) {
  const pal = useCanvasPalette()
  const [open, setOpen] = useState(false)
  const [runPop, setRunPop] = useState<{ x: number; y: number } | null>(null)
  const [running, setRunning] = useState(false)
  const [msg, setMsg] = useState<{ text: string; bad: boolean } | null>(null)
  const [runNonce, setRunNonce] = useState(0)
  const runBtnRef = useRef<HTMLButtonElement>(null)
  const popRef = useRef<HTMLDivElement>(null)
  // Focus lands here after a run fires: `▶ Run` is disabled the same tick, and a
  // disabled button cannot hold focus, so focusing it drops the keyboard to <body>.
  const openBtnRef = useRef<HTMLButtonElement>(null)
  const steps = def.nodes.filter(n => n.type !== '_meta').length
  const openSelf = () => onOpen(def)
  const tc = triggerChip(def)
  const lr = def.last_run
  const rowInputs = declaredInputs(def.nodes)
  const needsPr = rowInputs.length > 0
  // Read "already running" from the SERVER's last run, not from local state: after a
  // reload the local flag is gone but the run is still going, and a second ▶ Run
  // would review the same PR twice.
  const liveNow = lr != null && isLiveStatus(lr.status)
  const runTitle = liveNow ? 'Already running — open it to watch or stop it.'
    : steps <= 1 ? 'Nothing to run yet — add a step first.'
    : 'Run this workflow now'
  // focus first, then close: by the time a state updater runs the button may already
  // be re-rendering as disabled, and a disabled button cannot take focus.
  const closeRunPop = useCallback(() => { runBtnRef.current?.focus(); setRunPop(null) }, [])
  // Dismiss WITHOUT pulling focus back — for outside-click and scroll, where the user
  // has already moved on and yanking focus to this row would be the rude answer.
  const dismissRunPop = useCallback(() => setRunPop(null), [])
  // The builder closes its popover from a click handler on the whole canvas; the
  // listing has no such root, so an open popover would have no way out — the confirm
  // shape has Cancel, but the PR shape has nothing beyond Escape-while-focused.
  useEffect(() => {
    if (!runPop) return
    // CAPTURE phase, and mousedown rather than click: `onRunClick` stops propagation
    // and React delegates at its own root container, so a bubble-phase document
    // listener never saw another row's click — two rows could hold open popovers at
    // once. Capture runs first, so the trigger and the popover must be excluded here.
    const away = (e: Event) => {
      // globalThis.Node: bare `Node` is @xyflow/react's graph node in this file.
      const t = e.target as globalThis.Node | null
      if (t && (popRef.current?.contains(t) || runBtnRef.current?.contains(t))) return
      dismissRunPop()
    }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') closeRunPop() }
    // The popover is position:fixed at click-time coordinates and the listing scrolls,
    // so it would drift and end up floating over an unrelated row. Close it instead of
    // repositioning: this is a destructive confirm, and one anchored to the wrong row
    // is worse than one that made you click again. Capture, because the scroller is a
    // div — a bubble listener on window never sees it.
    document.addEventListener('mousedown', away, true)
    document.addEventListener('keydown', esc)
    window.addEventListener('resize', dismissRunPop)
    window.addEventListener('scroll', dismissRunPop, true)
    return () => {
      document.removeEventListener('mousedown', away, true)
      document.removeEventListener('keydown', esc)
      window.removeEventListener('resize', dismissRunPop)
      window.removeEventListener('scroll', dismissRunPop, true)
    }
  }, [runPop, closeRunPop, dismissRunPop])
  const onRunClick = (e: ReactMouseEvent) => {
    e.stopPropagation()
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    const h = needsPr ? RUN_POP_H.pr : RUN_POP_H.confirm
    // right-aligned to the button (the cluster sits at the row's right edge, so
    // the builder's left-aligned math would hang the popover off the viewport)
    const x = Math.min(Math.max(r.right - 260, 8), window.innerWidth - 268)
    const below = r.bottom + 8
    setRunPop({ x, y: below + h > window.innerHeight ? r.top - 8 - h : below })
  }
  // Fire WITHOUT saving first. The builder saves because its canvas may be dirty; a
  // listed row is already persisted, and a PUT here would bump `version` on every run.
  const fire = (triggerPayload?: Record<string, unknown>) => {
    // NOT closeRunPop: that focuses ▶ Run, which `setRunning(true)` disables on the
    // same tick — a disabled button cannot hold focus, so the keyboard fell to <body>
    // on every run. Park focus on the row's open-chevron, which stays enabled.
    dismissRunPop()
    openBtnRef.current?.focus()
    setMsg(null)
    setRunning(true)
    // Open the drawer NOW, before the POST settles: runDefinition holds the request
    // for the whole run (minutes), but the run row exists server-side within a second.
    setOpen(true)
    setRunNonce(n => n + 1)
    workflowService.runDefinition(def.id, projectId,
      triggerPayload && Object.keys(triggerPayload).length ? { trigger_payload: triggerPayload } : undefined)
      .catch(e => {
        // A TIMEOUT IS NOT A FAILURE — the run executes inside the request, so the
        // client giving up says nothing about the server, which is still going.
        // The client waits 300s but nginx `proxy_read_timeout` is 120s, so on cloud
        // the giving-up party is nginx: that arrives as a 504 RESPONSE, not a client
        // abort, so `code` is ERR_BAD_RESPONSE and the code-only test missed it —
        // reporting a red failure over a live run, next to a re-armed Run button.
        const err = e as { code?: string; response?: { status?: number; data?: { detail?: string } } }
        const status = err.response?.status
        const stillRunning = err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT'
          || status === 502 || status === 504
        if (stillRunning) {
          setMsg({ bad: false, text: 'Still running — this is taking a while. Watch it below; don’t run it again or it will review the PR twice.' })
        } else if (status === 409) {
          // The server's re-entrancy guard: another tab (or the builder) already has
          // this workflow running against this PR. Not an error the user caused, and
          // its message is the whole explanation — show it plainly, not in red.
          setMsg({ bad: false, text: err.response?.data?.detail || 'This workflow is already running.' })
        } else {
          setMsg({ bad: true, text: err.response?.data?.detail || 'Could not run the workflow.' })
        }
      })
      // ALWAYS refresh, success or timeout. `setRunning(false)` alone re-enabled the
      // button the moment the request gave up — under a line telling the user not to
      // run it again. Refreshing arms `liveNow` from the server's own run row, so the
      // button stays disabled while the run it started is genuinely still going.
      .finally(() => { setRunning(false); setRunNonce(n => n + 1); onDefsRefresh() })
  }
  // a PR pinned on the trigger pre-fills the popover, same as in the builder
  const trigCfg = ((def.nodes.find(n => n.type === 'trigger')?.config ?? {}) as Record<string, unknown>)
  const pinnedPr = (((trigCfg.cfg ?? {}) as Record<string, unknown>).pr ?? trigCfg.pr)
  return (
    <Box role="listitem" aria-label={def.name} borderTop={first ? undefined : '1px solid'} borderColor="border.subtle">
      <Box style={{ display: 'grid', gridTemplateColumns: GRID_COLS, gap: '14px', alignItems: 'center' }}
        px="20px" py="14px" _hover={{ bg: 'bg.hover' }}>
        <Box cursor="pointer" minW="0" onClick={openSelf}>
          {/* title: the actions column took 82px off this one, so a long name now
              truncates sooner and the full text has to stay recoverable on hover. */}
          <Text fontSize="14px" fontWeight={700} color="fg.default" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={def.name}>{def.name}</Text>
          <Text fontSize="12px" color="fg.muted" mt="2px" fontFamily={MONO}>{steps} step{steps === 1 ? '' : 's'} · v{def.version}</Text>
        </Box>
        <Flex align="center" gap="6px" px="10px" py="4px" borderRadius="999px" border="1px solid" borderColor="border.default"
          bg="bg.subtle" fontSize="12px" fontWeight={600} color="fg.muted" style={{ width: 'fit-content' }}>
          <Text as="span">{tc.ic}</Text><Text as="span">{tc.label}</Text>
        </Flex>
        <Box minW="0">
          {lr ? (
            <>
              {/* overflow:hidden is the invariant, not the polish. Every child here is
                  nowrap, so without it the chip's contents PAINT past `maxWidth` into
                  the next grid column — which is exactly how "› history" ended up on
                  top of the run squares. Clipping keeps a too-narrow window ugly
                  instead of broken. */}
              <Flex align="center" gap="8px" px="11px" py="7px" borderRadius="9px" border="1px solid" borderColor="border.default"
                bg="bg.subtle" cursor="pointer" overflow="hidden" style={{ width: 'fit-content', maxWidth: '100%' }}
                _hover={{ borderColor: 'accent.solid' }}
                // Side effects belong outside the updater (React double-invokes those in
                // StrictMode). Clearing on BOTH directions also stops a stale "still
                // running" line surviving a collapse/expand forever.
                onClick={() => { setMsg(null); setOpen(o => !o) }}>
                <Box w="8px" h="8px" borderRadius="50%" flexShrink={0} style={{ background: pal.runStatusColor[lr.status] ?? pal.muted }} />
                <Text fontSize="12.5px" fontWeight={700} flexShrink={0} whiteSpace="nowrap" style={{ color: pal.runStatusColor[lr.status] ?? pal.muted }}>{statusLabel(lr.status)}</Text>
                {/* The one part allowed to give. Losing the tail of "· #4 · 4 d ago" costs
                    the least: the status, the counts and the affordance all still read. */}
                <Text fontSize="11.5px" color="fg.muted" whiteSpace="nowrap" minW="0" overflow="hidden" textOverflow="ellipsis">· #{lr.id} · {relTime(lr.finished_at)}</Text>
                {lr.ok_count != null && lr.failed_count != null && (
                  <Text fontFamily={MONO} fontSize="11px" whiteSpace="nowrap" flexShrink={0}>
                    <Text as="span" style={{ color: pal.successText }}>✓{lr.ok_count}</Text>
                    {' '}
                    <Text as="span" style={{ color: lr.failed_count > 0 ? pal.dangerText : pal.muted, opacity: lr.failed_count > 0 ? 1 : 0.6 }}>✗{lr.failed_count}</Text>
                  </Text>
                )}
                {/* Name the affordance. A bare caret on a status chip gave no clue
                    that a run-history shortcut lived under it. */}
                <Text as="span" fontSize="11px" fontWeight={600} color="fg.muted" whiteSpace="nowrap" flexShrink={0}>
                  {open ? '⌄ history' : '› history'}
                </Text>
              </Flex>
              {isHidden(lr) ? (
                <Text fontSize="11.5px" color="fg.muted" mt="3px" title={hiddenSentence(lr.hidden_by!, 'banner')}>{HIDDEN.reason}</Text>
              ) : lr.reason ? (
                <Text fontSize="11.5px" color="fg.muted" mt="3px" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={lr.reason}>{lr.reason}</Text>
              ) : null}
            </>
          ) : (
            <Flex align="center" gap="8px" px="11px" py="7px" borderRadius="9px" border="1px dashed" borderColor="border.default"
              style={{ width: 'fit-content', opacity: 0.7 }}>
              <Box w="8px" h="8px" borderRadius="50%" style={{ background: pal.muted, opacity: 0.5 }} />
              <Text fontSize="12.5px" color="fg.muted">Never run</Text>
            </Flex>
          )}
        </Box>
        {/* run-history dots — last ≤8 runs, oldest→newest; green is earned */}
        <Flex align="center" gap="4px">
          {(def.recent_statuses ?? []).length === 0 ? (
            <Text fontSize="11px" color="fg.muted" style={{ opacity: 0.5 }}>—</Text>
          ) : (def.recent_statuses ?? []).map((s, i) => (
            <Box key={i} w="9px" h="14px" borderRadius="3px" flexShrink={0} title={statusLabel(s)}
              style={{
                background: s === 'done' ? pal.successText : s === 'handled' ? pal.warnText : s === 'failed' ? pal.dangerText : pal.muted,
                opacity: s === 'done' || s === 'handled' || s === 'failed' ? 0.85 : 0.35,
              }} />
          ))}
        </Flex>
        <Flex align="center">
          <Box px="10px" py="3px" borderRadius="20px" fontSize="11px" fontWeight={700} border="1px solid"
            bg={def.is_active ? 'success.subtle' : 'bg.subtle'} color={def.is_active ? 'success.solid' : 'fg.muted'}
            borderColor={def.is_active ? 'success.solid' : 'border.default'}>{def.is_active ? 'Active' : 'Draft'}</Box>
        </Flex>
        <Flex align="center" justify="flex-end" gap="8px">
          <Button variant="ghost" color="fg.muted" fontSize="11px" fontWeight={600} px="10px" py="4px" h="auto"
            aria-label={`${def.is_active ? 'Deactivate' : 'Activate'} ${def.name}`}
            onClick={e => { e.stopPropagation(); onSetActive(def, !def.is_active) }}>{def.is_active ? 'Deactivate' : 'Activate'}</Button>
          {/* Draft rows get this too, never disabled: Activate only arms the GitHub
              webhook, and build → run → check → activate is the main path. */}
          {/* title on the WRAPPER, not the button: Chromium does not dispatch mouse
              events to a disabled control, so a title there never shows — and the
              disabled states are exactly the ones that have to explain themselves. */}
          <Box as="span" display="inline-flex" title={runTitle}>
            <Button ref={runBtnRef} variant="outline" color="accent.solid" fontSize="11px" fontWeight={700}
              px="10px" py="4px" h="auto" minW="82px" loading={running} loadingText="Running"
              disabled={running || liveNow || steps <= 1} aria-label={`Run ${def.name}`}
              onClick={onRunClick}>▶ Run</Button>
          </Box>
          <Box as="span" display="inline-flex" title={liveNow || running ? 'Running — stop it before you delete it.' : 'Delete workflow'}>
            <IconButton aria-label={`Delete ${def.name}`} disabled={liveNow || running} onClick={() => onDelete(def)}>
              <Trash2 size={14} />
            </IconButton>
          </Box>
          <Button ref={openBtnRef} variant="plain" fontSize="16px" color="fg.muted" aria-label={`Open ${def.name}`}
            onClick={openSelf}>›</Button>
        </Flex>
      </Box>
      {/* outside the grid on purpose — inside it, this strip would become a 7th
          cell and shove the column geometry around */}
      {msg && (
        <Box px="20px" py="6px">
          <Text fontSize="11.5px" color={msg.bad ? 'danger.solid' : 'fg.muted'}>{msg.text}</Text>
        </Box>
      )}
      {/* gated on `open` alone: a never-run workflow has no last_run, and gating on
          it meant firing from such a row showed nothing at all. The drawer fetches
          its own runs and renders its own empty state. */}
      {open && <RecentRunsDrawer projectId={projectId} def={def} nonce={runNonce} running={running} onOpen={onOpen} onDefsRefresh={onDefsRefresh} />}
      {/* ref wrapper (no styles — both popovers are position:fixed) so the capture-phase
          outside-click listener can tell "inside the popover" from "somewhere else". */}
      {runPop && (
        <Box ref={popRef}>
          {/* The SAME dialog the builder uses, from the same declaration. A row that
              could only ever ask for a PR meant a workflow with its own inputs had to be
              opened to be run — which is how the builder and the row drift apart. */}
          {rowInputs.length
            ? <RunInputsPopover x={runPop.x} y={runPop.y} busy={running} label={`Run ${def.name}`} inputs={rowInputs}
                title={`Run "${def.name}"?`} connRepo={connRepo}
                initial={typeof pinnedPr === 'string' ? { pr_number: pinnedPr } : undefined}
                onSubmit={payload => fire(payload)} onClose={closeRunPop} />
            : <RunConfirmPopover x={runPop.x} y={runPop.y} busy={running} name={def.name}
                onConfirm={() => fire()} onClose={closeRunPop} />}
        </Box>
      )}
    </Box>
  )
}

export function WorkflowList({ defs, projectId, connRepo, onCreate, onOpen, onSetActive, onDefsRefresh }: {
  defs: WorkflowDef[]; projectId: number; connRepo: string
  onCreate: () => void
  onOpen: (d: WorkflowDef, opts?: { view?: 'build' | 'runs'; runId?: number }) => void
  onSetActive: (d: WorkflowDef, active: boolean) => void
  onDefsRefresh: () => void
}) {
  const empty = defs.length === 0
  const [removing, setRemoving] = useState<WorkflowDef | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const remove = (d: WorkflowDef) => {
    setBusy(true); setError('')
    workflowService.deleteDefinition(d.id, projectId)
      .then(() => { setRemoving(null); onDefsRefresh() })
      .catch(e => setError(extractError(e, 'Could not delete the workflow.')))
      .finally(() => setBusy(false))
  }
  return (
    <Box h="100%" overflow="auto" p="28px 32px" bg="bg.canvas" layerStyle="ground" color="fg.default">
      {removing && (
        <ConfirmDialog title={`Delete "${removing.name}"?`}
          consequence="It stops running, and its past runs can no longer be opened from here. This can’t be undone."
          action="Delete" busy={busy} error={error}
          onConfirm={() => remove(removing)} onCancel={() => { setRemoving(null); setError('') }} />
      )}
      <Flex align="center" justify="space-between" mb="22px">
        <Box>
          <Heading level={2}>Workflows</Heading>
          <Text fontSize="13px" color="fg.muted" mt="3px">Automations that read, decide, and act — with you in the loop.</Text>
        </Box>
        <Button variant="solid" onClick={onCreate} fontSize="13px" px="16px" py="9px" h="auto">＋ Create workflow</Button>
      </Flex>
      {empty ? (
        <EmptyState
          icon={<Workflow size={40} strokeWidth={1.5} />}
          title="No workflows yet"
          description="Build one from a template or a blank canvas."
          action={<Button variant="solid" onClick={onCreate} fontSize="13px" px="16px" py="9px" h="auto">＋ Create workflow</Button>}
        />
      ) : (
        <Box border="1px solid" borderColor="border.default" borderRadius="12px" overflow="hidden" bg="bg.surface" style={{ maxWidth: '1120px' }}>
          <Box style={{ display: 'grid', gridTemplateColumns: GRID_COLS, gap: '14px' }} px="20px" py="11px"
            borderBottom="1px solid" borderColor="border.default" bg="bg.subtle">
            <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">WORKFLOW</Text>
            <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">TRIGGER</Text>
            <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">LAST RUN</Text>
            <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">HISTORY</Text>
            <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.06em" color="fg.muted">STATUS</Text>
            <Box />
          </Box>
          <Box role="list" aria-label="Workflows">
            {defs.map((d, i) => (
              <WorkflowListRow key={d.id} def={d} projectId={projectId} first={i === 0} connRepo={connRepo}
                onOpen={onOpen} onSetActive={onSetActive} onDelete={setRemoving} onDefsRefresh={onDefsRefresh} />
            ))}
          </Box>
        </Box>
      )}
    </Box>
  )
}
