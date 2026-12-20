import { useState, useEffect, useCallback, useRef, useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Flex, Text, colors } from '../../../design-system'
import { Button } from '@varic/ui'
import { Inbox, MessageSquare, Plus } from '@varic/ui/icons'
import type { TicketRow } from '../../../services/devtoolsService'
import { devtoolsService } from '../../../services'
import NewTicketModal from './NewTicketModal'
import { SidePanel } from './SidePanel'
import { Column } from './Column'
import { RefreshButton } from './RefreshButton'
import { RunStatusBanner } from './RunStatusBanner'
import { RunAllButton, RunSelectedButton, DeselectAllButton } from './RunButtons'
import { isRunEligible, columnOf, deliveryFailed, unreviewedCount, BOARD_COLUMNS } from './utils'
import { costBasis } from '../../../components/ClaudeAccess/claudeAccess'
import { extractError } from '../../../utils/apiError'
import { RunsWhere } from '../../../components/WorkspaceKind'
import { useOpenHarness } from '../navigation'
import { queueRefusal } from './utils'
import type { CostBasis } from '../../../components/ClaudeAccess/claudeAccess'
import type { DeliveryContext } from './deliveryFailure'
import { useRenameOutcome } from './useRenameOutcome'

// ─── Main ─────────────────────────────────────────────────────────────────────

interface Props {
  projectId: number
  tickets: TicketRow[]
  onRefresh: () => void
  streamId?: number | null
  /** The workstream's Retry delivery is with the runner. */
  delivering?: boolean
  /** A sync or ship is running on the workstream. */
  busy?: boolean
  /** The workstream's branch, and whether it is one the person chose. */
  ownBranch?: string
  userOwned?: boolean
  onOpenChat?: () => void
}

export default function TicketsTab({ projectId, tickets: allTickets, onRefresh, streamId = null, delivering = false, busy = false, ownBranch = '', userOwned = false, onOpenChat }: Props) {
  // Scope the board to the selected Stream (null = General = unassigned tickets).
  const tickets = useMemo(
    () => allTickets.filter(t => (streamId === null ? !t.stream_id : t.stream_id === streamId)),
    [allTickets, streamId],
  )
  const [selected, setSelected]         = useState<TicketRow | null>(null)
  // Whether a ticket's dollar figure is money charged or plan usage: the project's CURRENT
  // choice of how it pays for Claude.
  const [basis, setBasis] = useState<CostBasis>('spend')
  useEffect(() => {
    setBasis('spend')
    if (!projectId) return
    let live = true
    devtoolsService.getProject(projectId)
      .then(p => { if (live) setBasis(costBasis(p.model_access)) })
      .catch(() => {})
    return () => { live = false }
  }, [projectId])
  // Deep-link focus (from the preview's "Building <id> now →"): open that ticket's detail so the
  // user lands on it instead of hunting the board. Retries until the ticket is in the list (it
  // loads on board entry), then clears the param so it doesn't re-fire.
  const [searchParams, setSearchParams] = useSearchParams()
  const focusId = searchParams.get('focus')
  useEffect(() => {
    if (!focusId) return
    const t = tickets.find(x => x.id === focusId)
    if (!t) return
    setSelected(t)
    setSearchParams(p => { const n = new URLSearchParams(p); n.delete('focus'); return n }, { replace: true })
  }, [focusId, tickets, setSearchParams])
  const [newTicketOpen, setNewTicketOpen] = useState(false)
  const [resetting, setResetting]       = useState(false)
  const [refreshing, setRefreshing]     = useState(false)
  const [batching, setBatching]         = useState(false)
  const [stopping, setStopping]         = useState<Set<string>>(new Set())
  const [runSelected, setRunSelected]   = useState<Set<string>>(new Set())
  // `harness`: the refusal is fixed by choosing the project's AI, so the toast offers that.
  const [runToast, setRunToast]         = useState<{ type: 'success' | 'error'; message: string; harness?: boolean } | null>(null)
  const openHarness = useOpenHarness()
  // Push under a different name: the editor is open in the side panel for the selected ticket.
  const [renameOpen, setRenameOpen]     = useState(false)
  const rename = useRenameOutcome(tickets, message => setRunToast({ type: 'success', message }))
  const batchingRef                     = useRef(false)

  const handleRefresh = useCallback(() => {
    if (refreshing) return
    setRefreshing(true)
    onRefresh()
    setTimeout(() => setRefreshing(false), 600)
  }, [refreshing, onRefresh])

  // The board also updates by itself while a ticket is queued or running: the page that
  // owns `tickets` polls (useBoardLive), one request at a time, only while the document is
  // visible, and stops when nothing is active. An earlier always-on 5s poll of this heavy
  // list was removed for load; this one is bounded by those three conditions.

  const runBatch = useCallback((ids: string[]) => {
    if (batchingRef.current || ids.length === 0) return
    batchingRef.current = true
    setBatching(true)
    setRunToast(null)
    // Queue each ticket by patching its status to 'queued'.
    Promise.allSettled(
      ids.map(id => devtoolsService.patchTicket(id, { current_status: 'ready', new_status: 'queued' }, projectId))
    )
      .then(results => {
        const total  = ids.length
        const ok     = results.filter(r => r.status === 'fulfilled').length
        const failed = total - ok
        if (ok === 0) {
          // The server's own sentence when it gave one ("No AI chosen for this project — …").
          const why = results.map(r => (r.status === 'rejected' ? extractError(r.reason, '') : '')).find(Boolean)
          setRunToast(queueRefusal(why, total))
        } else if (failed === 0) {
          setRunToast({ type: 'success', message: `Queued ${ok} ticket${ok === 1 ? '' : 's'}` })
        } else {
          setRunToast({ type: 'success', message: `Queued ${ok} of ${total} — ${failed} failed` })
        }
        setRunSelected(new Set())
        onRefresh()
      })
      .finally(() => {
        batchingRef.current = false
        setBatching(false)
      })
  }, [projectId, onRefresh])

  // Auto-dismiss success toasts after 4s; cleared on change/unmount so we never
  // setState on an unmounted component. Error toasts persist until next action.
  useEffect(() => {
    if (runToast?.type !== 'success') return
    const t = setTimeout(() => setRunToast(null), 4000)
    return () => clearTimeout(t)
  }, [runToast])

  // Keep selected ticket data fresh after refresh; prune ineligible run-selections
  useEffect(() => {
    if (selected) {
      const fresh = tickets.find(t => t.id === selected.id)
      if (fresh) setSelected(fresh)
    }
    setRunSelected(prev => {
      const next = new Set<string>()
      prev.forEach(id => {
        const t = tickets.find(x => x.id === id)
        if (t && isRunEligible(t)) next.add(id)
      })
      return next.size === prev.size ? prev : next
    })
  }, [tickets])

  const handleReset = (ticket: TicketRow) => {
    setResetting(true)
    // Reset is offered only for blocked tickets (SidePanel header button) → ready, to retry.
    // Use the ticket's real current status so the C8 transition guard passes.
    devtoolsService.patchTicket(ticket.id, { current_status: ticket.status, new_status: 'ready' }, projectId)
      .then(() => {
        onRefresh()
        setSelected(prev => (prev?.id === ticket.id ? null : prev))
      })
      .catch(() => {
        // On a status drift the PATCH 409s — refresh so the panel shows the true status
        // instead of a stale Reset that would keep failing.
        onRefresh()
        setRunToast({ type: 'error', message: `Failed to reset ${ticket.id}` })
      })
      .finally(() => setResetting(false))
  }

  const handleDeleteTicket = (ticketId: string) => {
    devtoolsService.deleteTicket(ticketId, projectId)
      .then(() => {
        setRunToast({ type: 'success', message: `Deleted ${ticketId}` })
        onRefresh()
        if (selected?.id === ticketId) setSelected(null)
      })
      .catch(() => {
        setRunToast({ type: 'error', message: `Failed to delete ${ticketId}` })
      })
  }

  // No confirm: a stop loses nothing (what the run committed stays on its branch) and the
  // ticket ends blocked with "Stopped by you", one Reset from running again.
  const handleStop = (ticketId: string) => {
    setStopping(prev => new Set(prev).add(ticketId))
    devtoolsService.stopTicket(ticketId, projectId)
      .then(() => onRefresh())
      .catch((e: { response?: { data?: { detail?: string } } }) => {
        setRunToast({ type: 'error', message: e?.response?.data?.detail ?? `Could not stop ${ticketId}` })
        onRefresh()
      })
      // From here the server's `stop_requested` is what keeps the button on "Stopping…".
      .finally(() => setStopping(prev => { const next = new Set(prev); next.delete(ticketId); return next }))
  }

  const handleRetryDelivery = (ticketId: string) => {
    devtoolsService.retryTicketDelivery(ticketId, projectId)
      .then(() => { setRunToast({ type: 'success', message: `Delivering ${ticketId} again` }); onRefresh() })
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        setRunToast({ type: 'error', message: e?.response?.data?.detail ?? `Could not retry delivery of ${ticketId}` }))
  }

  const handleSelect = (ticket: TicketRow) => {
    setRenameOpen(false)
    setSelected(prev => prev?.id === ticket.id ? null : ticket)
  }

  const delivery: DeliveryContext = {
    busy, delivering, ownBranch, userOwned,
    onRetry: handleRetryDelivery,
    // The editor lives in the side panel only: open it there, focused.
    onRename: id => { setSelected(tickets.find(t => t.id === id) ?? null); setRenameOpen(true) },
  }

  const toggleRun = useCallback((id: string) => {
    setRunSelected(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }, [])

  const readyIds  = tickets
    .filter(t => isRunEligible(t))
    .map(t => t.id)
  const readyCount = readyIds.length

  const inProgressCount = tickets.filter(t => t.status === 'in_progress').length
  const queuedCount     = tickets.filter(t => t.status === 'queued').length
  const hasActiveRuns   = inProgressCount > 0 || queuedCount > 0

  // One stream-level progress bar in the board header (the per-column bars died with
  // the vertical axis — a column's own count is already its header number).
  // Done here means delivered too: finished work that never left this machine is not counted.
  const doneCount = tickets.filter(t => t.status === 'done' && !deliveryFailed(t)).length
  const totalCount = tickets.length
  // Counted done above, and named beside it: delivered, with no reviewer's verdict.
  const unreviewed = unreviewedCount(tickets)
  const donePct = totalCount > 0 ? (doneCount / totalCount) * 100 : 0

  return (
    <Flex h="100%" overflow="hidden">
      {/* Board */}
      <Box flex="1" overflow="hidden" minW={0} display="flex" flexDir="column">
        {/* Run status banner */}
        <RunStatusBanner inProgressCount={inProgressCount} queuedCount={queuedCount} />
        {/* Board toolbar */}
        <Flex
          align="center"
          justify="space-between"
          gap="7px"
          px="12px"
          py="7px"
          borderBottom={`1px solid ${colors.border}`}
          bg={colors.headerBg}
          flexShrink={0}
        >
          <style>{`.dt-checkbox{opacity:0}.dt-checkbox-on{opacity:1}.dt-ticket-card:hover .dt-checkbox{opacity:1}.dt-checkbox:focus-visible{opacity:1;outline:none}.dt-checkbox:hover{border-color:${colors.accent}}`}</style>
          {/* Stream progress — the one done/total on this board */}
          <Flex align="center" gap="8px" minW={0} flex="1" maxW="400px">
            <Box flex="1" h="2px" bg={colors.border} borderRadius="1px" overflow="hidden">
              <Box h="100%" bg={colors.riskOn} borderRadius="1px" w={`${donePct}%`} transition="width 0.3s" />
            </Box>
            <Text fontFamily="mono" fontSize="10px" color={colors.muted} flexShrink={0}>
              {doneCount}/{totalCount} done
            </Text>
            {unreviewed > 0 && (
              <Text fontFamily="mono" fontSize="10px" fontWeight={700} color={colors.warn} flexShrink={0} role="status"
                title="Done and delivered, but the review could not run. The reason is on each ticket.">
                · {unreviewed} not reviewed
              </Text>
            )}
          </Flex>
          <Flex align="center" gap="7px" flexShrink={0}>
            <RunsWhere />
            {runSelected.size === 0 ? (
              <RunAllButton count={readyCount} onRun={() => runBatch(readyIds)} hasActiveRuns={hasActiveRuns} />
            ) : (
              <>
                <RunSelectedButton count={runSelected.size} batching={batching} onRun={() => runBatch([...runSelected])} />
                <DeselectAllButton onClick={() => setRunSelected(new Set())} />
              </>
            )}
            <RefreshButton loading={refreshing} onClick={handleRefresh} />
          </Flex>
        </Flex>
        {totalCount === 0 ? (
          <Flex flex="1" minH="0" align="center" justify="center" px="24px" py="28px">
            <Flex direction="column" align="center" textAlign="center" gap="12px" maxW="420px">
              <Flex
                w="40px"
                h="40px"
                borderRadius="10px"
                align="center"
                justify="center"
                bg={colors.sectionBg}
                border={`1px solid ${colors.border}`}
                color={colors.muted}
              >
                <Inbox size={22} strokeWidth={1.5} />
              </Flex>
              <Box>
                <Text fontFamily="body" fontSize="15px" fontWeight={750} color={colors.text}>
                  No tickets on this board
                </Text>
                <Text fontFamily="body" fontSize="12.5px" color={colors.muted} lineHeight="1.5" mt="4px">
                  Add a ticket directly, or open Chat and ask the agents to break the work into tickets.
                </Text>
              </Box>
              <Flex align="center" justify="center" gap="8px" wrap="wrap">
                <Button
                  onClick={() => setNewTicketOpen(true)}
                  h="30px"
                  minH="30px"
                  px="12px"
                  borderRadius="7px"
                  fontSize="12px"
                  fontWeight={700}
                  display="inline-flex"
                  alignItems="center"
                  gap="6px"
                >
                  <Plus size={13} /> Add ticket
                </Button>
                {onOpenChat && (
                  <Button
                    variant="ghost"
                    onClick={onOpenChat}
                    h="30px"
                    minH="30px"
                    px="12px"
                    borderRadius="7px"
                    border={`1px solid ${colors.border}`}
                    bg={colors.cardBg}
                    color={colors.text}
                    fontSize="12px"
                    fontWeight={650}
                    display="inline-flex"
                    alignItems="center"
                    gap="6px"
                    _hover={{ bg: colors.rowHover }}
                  >
                    <MessageSquare size={13} /> Open chat
                  </Button>
                )}
              </Flex>
            </Flex>
          </Flex>
        ) : (
          <Flex flex="1" overflowX="auto" overflowY="hidden">
            {BOARD_COLUMNS.map(status => (
              <Column
                key={status}
                status={status}
                tickets={tickets.filter(t => columnOf(t) === status)}
                selectedId={selected?.id ?? null}
                onSelect={handleSelect}
                onAdd={status === 'ready' ? () => setNewTicketOpen(true) : undefined}
                runSelected={runSelected}
                onToggleRun={toggleRun}
                onDelete={handleDeleteTicket}
                onStop={handleStop}
                stopping={stopping}
                delivery={delivery}
                costBasis={basis}
              />
            ))}
          </Flex>
        )}
      </Box>

      {/* Side panel */}
      {selected && (
        <SidePanel
          ticket={selected}
          onClose={() => { setRenameOpen(false); setSelected(null) }}
          onReset={handleReset}
          resetting={resetting}
          projectId={projectId}
          runEligible={isRunEligible(selected)}
          onRun={runBatch}
          batching={batching}
          onStop={handleStop}
          stopping={stopping.has(selected.id)}
          delivery={delivery}
          undelivered={tickets.filter(deliveryFailed).length}
          renameOpen={renameOpen}
          onRenameOpenChange={setRenameOpen}
          onRenameSent={(name, pattern) => { if (streamId !== null) rename.remember(streamId, selected.id, name, pattern); onRefresh() }}
          renameLine={streamId !== null ? rename.lines[streamId] ?? '' : ''}
        />
      )}

      {newTicketOpen && (
        <NewTicketModal
          projectId={projectId}
          streamId={streamId}
          onClose={() => setNewTicketOpen(false)}
          onCreated={() => { onRefresh(); setNewTicketOpen(false) }}
        />
      )}

      {/* Always mounted so the toast's words are announced: a live region inserted together
          with its text is often missed. */}
      <Text srOnly aria-live="polite">{runToast?.message ?? ''}</Text>
      {/* Run toast notification */}
      {runToast && (
        <Box
          position="fixed"
          bottom="24px"
          right="24px"
          zIndex={9999}
          bg={runToast.type === 'error' ? colors.riskOffLight : `${colors.riskOn}22`}
          border={`1px solid ${runToast.type === 'error' ? colors.riskOff : `${colors.riskOn}66`}`}
          borderRadius="8px"
          px="14px"
          py="10px"
          display="flex"
          alignItems="center"
          gap="10px"
          boxShadow="0 4px 16px rgba(0,0,0,0.12)"
          maxW="360px"
        >
          <Text
            fontFamily="body"
            fontSize="13px"
            color={runToast.type === 'error' ? colors.riskOff : colors.riskOn}
            flex="1"
          >
            {runToast.message}
          </Text>
          {runToast.harness && (
            <Button size="sm" variant="outline" flexShrink={0} onClick={() => { setRunToast(null); openHarness() }}>
              Choose AI
            </Button>
          )}
          <Button
            onClick={() => setRunToast(null)}
            bg="none"
            border="none"
            color={runToast.type === 'error' ? colors.riskOff : colors.riskOn}
            fontSize="14px"
            h="auto"
            minH="auto"
            px="2px"
            py="0"
            flexShrink={0}
            aria-label="Dismiss"
            _hover={{ bg: 'none' }}
          >
            ✕
          </Button>
        </Box>
      )}
    </Flex>
  )
}
