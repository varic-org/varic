import { WORKSPACE_NAMING_HREF } from '../SettingsTab/NamingInherited'
import { useState, useEffect } from 'react'
import { Box, Flex, Text, colors } from '../../../design-system'
import { Button, Link } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { RunStatusOut, TicketRow } from '../../../services/devtoolsService'
import TypeBadge from '../TypeBadge'
import StatusBadge from '../StatusBadge'
import EditTicketModal from './EditTicketModal'
import { prLabel } from '../WorkflowsTab/nodeLogFormat'
import { canStop, deliveryFailed, notReviewed, stopState, whereTheWorkIs } from './utils'
import { DeliveryFailureSection } from './DeliveryFailureSection'
import type { DeliveryContext } from './deliveryFailure'

/**
 * What the last run of this ticket ACTUALLY got injected — off that run's
 * RunJob.injected_context, read through /tickets/{id}/run-status/ (which already
 * resolves the newest job on both stacks). VERTICALS_TO_KNOWLEDGE_PLAN §2.4.
 *
 * The Knowledge tab shows what is STORED. This shows what was USED, and the two
 * are deliberately separate: an edit that silently changes nothing is exactly the
 * failure mode the shadow-mode bug had. So the three states stay distinct —
 * "not recorded" (older run / older backend) is never dressed up as "nothing",
 * and "nothing was injected" is stated out loud rather than rendered as a blank.
 */
function ContextUsedCard({ ticket, projectId }: { ticket: TicketRow; projectId: number }) {
  const [run, setRun] = useState<RunStatusOut | null>(null)
  const [ran, setRan] = useState(false)

  useEffect(() => {
    let alive = true
    setRun(null)
    setRan(false)
    devtoolsService.getRunStatus(ticket.id, projectId)
      // 404 = never claimed. Not an error, and not a card.
      .then(r => { if (alive) { setRun(r); setRan(true) } })
      .catch(() => {})
    return () => { alive = false }
  }, [ticket.id, projectId])

  if (!ran) return null

  const ctx = run?.injected_context
  const kbCount = ctx?.kb_ids?.length ?? 0
  const lessonCount = ctx?.lesson_ids?.length ?? 0
  const texts = ctx?.kb_texts ?? []
  const recorded = Boolean(ctx && (ctx.kb_ids || ctx.lesson_ids))
  const empty = recorded && kbCount === 0 && lessonCount === 0

  const line = !recorded
    ? 'Not recorded — this run predates per-run context tracking.'
    : empty
      ? 'Nothing was injected — no intent entries, no lessons.'
      : `${kbCount} intent ${kbCount === 1 ? 'entry' : 'entries'} · ${lessonCount} ${lessonCount === 1 ? 'lesson' : 'lessons'}`

  return (
    <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
      <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
        Context used
      </Text>
      <Text fontFamily="body" fontSize="12px" color={recorded && !empty ? colors.text : colors.muted} lineHeight="1.6">
        {line}
      </Text>
      {/* RAW ON PURPOSE — do NOT render these as markdown. The Knowledge tab authors in
          inline markdown, but this panel answers "what did this run actually see", and the
          run saw the source string, asterisks and all. Rendering it would hide the exact
          characters the model read. Author in markdown, audit in raw. */}
      {texts.length > 0 && (
        <Flex flexDir="column" gap="4px" mt="8px">
          {texts.map((t, i) => (
            <Text key={i} fontFamily="body" fontSize="11px" color={colors.muted} lineHeight="1.5" wordBreak="break-word">
              — {t}
            </Text>
          ))}
        </Flex>
      )}
    </Box>
  )
}

export function SidePanel({
  ticket: initialTicket, onClose, onReset, resetting, projectId, runEligible, onRun, batching, onStop, stopping,
  delivery, undelivered, renameOpen, onRenameOpenChange, onRenameSent, renameLine,
}: {
  ticket: TicketRow
  onClose: () => void
  onReset: (t: TicketRow) => void
  resetting: boolean
  projectId: number
  runEligible: boolean
  onRun: (ids: string[]) => void
  batching: boolean
  onStop: (id: string) => void
  stopping: boolean
  delivery: DeliveryContext
  undelivered: number
  renameOpen: boolean
  onRenameOpenChange: (open: boolean) => void
  onRenameSent: (name: string, pattern: string | null) => void
  renameLine: string
}) {
  const [ticket, setTicket] = useState(initialTicket)
  const [editModalOpen, setEditModalOpen] = useState(false)

  // The whole row, not its id: the board updates by itself now, and a panel that kept the
  // row it opened with showed `queued` (and offered Edit) on a ticket that had finished.
  useEffect(() => { setTicket(initialTicket) }, [initialTicket])

  // Edit is allowed in every state except the two where a ticket shouldn't be mutated:
  // in_progress (actively running — editing would race the runner) and done (terminal).
  // ready/queued/blocked are all editable — which also keeps a blocked ticket recoverable
  // (edit + Reset → ready to retry). The backend enforces the same rule on save.
  const isBlocked = ticket.status === 'blocked'
  const canEdit = ticket.status !== 'in_progress' && ticket.status !== 'done'
  // Blocked tickets surface their reason in the "Why it's blocked" card below, so the
  // banner is now in-progress-only ("Started: …") — no duplicate clamped reason.
  const showStatusBanner = ticket.status === 'in_progress'
  const stopFace = stopState(ticket, stopping)

  return (
    <Box w="350px" flexShrink={0} borderLeft={`1px solid ${colors.border}`} bg={colors.headerBg} display="flex" flexDir="column" h="100%">
      {/* Header */}
      <Flex align="center" justify="space-between" px="14px" py="11px" borderBottom={`1px solid ${colors.border}`} flexShrink={0} gap="8px">
        <Flex align="center" gap="6px" wrap="wrap" flex="1" minW={0}>
          <Text fontFamily="mono" fontSize="13px" fontWeight={700} color={colors.accent}>{ticket.id}</Text>
          <TypeBadge type={ticket.type} />
          <StatusBadge status={ticket.status} />
        </Flex>
        <Flex align="center" gap="6px" flexShrink={0}>
          <Button onClick={() => setEditModalOpen(true)} disabled={!canEdit} title={!canEdit ? 'In-progress or completed tickets can’t be edited' : ''} fontFamily="body" fontSize="11px" fontWeight={600} h="auto" minH="auto" px="10px" py="3px" borderRadius="5px" border={`1px solid ${colors.border}`} bg={colors.rowHover} color={colors.text} opacity={!canEdit ? 0.5 : 1} _hover={{ bg: colors.rowHover }}>
            Edit
          </Button>
          {isBlocked && (
            <Button onClick={() => onReset(ticket)} disabled={resetting} title="Reset to ready so it can run again" fontFamily="body" fontSize="11px" fontWeight={600} h="auto" minH="auto" px="10px" py="3px" borderRadius="5px" border={`1px solid ${colors.border}`} bg={colors.rowHover} color={colors.text} opacity={resetting ? 0.5 : 1} _disabled={{ opacity: 0.5 }} _hover={{ bg: colors.rowHover }}>
              {resetting ? '…' : 'Reset'}
            </Button>
          )}
          {canStop(ticket) && (
            <Button onClick={() => onStop(ticket.id)} disabled={stopFace.busy} title="Stop this ticket's run" fontFamily="body" fontSize="11px" fontWeight={600} h="auto" minH="auto" px="10px" py="3px" borderRadius="5px" border={`1px solid ${colors.border}`} bg={colors.rowHover} color={colors.text} opacity={stopFace.busy ? 0.6 : 1} _disabled={{ opacity: 0.6 }} _hover={{ bg: colors.rowHover }}>
              {stopFace.label}
            </Button>
          )}
          {runEligible && (
            <Button onClick={() => onRun([ticket.id])} disabled={batching} fontFamily="body" fontSize="11px" fontWeight={600} h="auto" minH="auto" px="10px" py="3px" borderRadius="5px" border={`1px solid ${colors.border}`} bg={colors.rowHover} color={colors.text} opacity={batching ? 0.6 : 1} _disabled={{ opacity: 0.6 }} _hover={{ bg: colors.rowHover }}>
              Run
            </Button>
          )}
          <Button onClick={onClose} bg="none" border="none" color={colors.muted} fontSize="18px" lineHeight={1} h="auto" minH="auto" px="4px" py="1px" _hover={{ bg: 'none' }}>×</Button>
        </Flex>
      </Flex>

      {/* Body - View Mode Only */}
      <Box flex="1" overflowY="auto" px="14px" py="14px">

        {showStatusBanner && (
          <Flex align="center" gap="8px" mb="16px" px="10px" py="7px" borderRadius="5px" bg={colors.inProgressBg} border={`1px solid ${colors.inProgressText}44`}>
            <Text fontFamily="body" fontSize="10px" color={colors.inProgressText} overflow="hidden" display="-webkit-box" css={{ WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}>
              {`Started: ${ticket.started_at ? new Date(ticket.started_at).toLocaleString() : '—'}`}
            </Text>
          </Flex>
        )}

        {/* Sections Container with 16px gap */}
        <Flex flexDir="column" gap="16px">

          {deliveryFailed(ticket) && (
            <DeliveryFailureSection
              ticket={ticket}
              projectId={projectId}
              ownBranch={delivery.ownBranch}
              userOwned={delivery.userOwned}
              undelivered={undelivered}
              busy={delivery.busy}
              delivering={delivery.delivering}
              editorOpen={renameOpen}
              onEditorOpenChange={onRenameOpenChange}
              onRetry={delivery.onRetry}
              onSent={onRenameSent}
              liveLine={renameLine}
            />
          )}

          {/* Why it's blocked Card — full, unclamped reason so the user knows what to fix.
              Falls back to a hint for tickets blocked before reasons were captured. */}
          {isBlocked && (
            <Box bg={`${colors.riskOff}0f`} borderRadius="8px" p="12px" border={`1px solid ${colors.riskOff}44`}>
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.riskOff} textTransform="uppercase" mb="8px" display="block">
                Why it's blocked
              </Text>
              <Text fontFamily="body" fontSize="12px" color={colors.text} lineHeight="1.6" whiteSpace="pre-wrap" wordBreak="break-word">
                {ticket.last_run_note || 'No reason was recorded — Reset to retry this ticket.'}
              </Text>
            </Box>
          )}

          {ticket.status === 'queued' && ticket.held_reason && (
            <Box bg={colors.warnLight} borderRadius="8px" p="12px" border={`1px solid ${colors.warn}`} role="status">
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.warn} textTransform="uppercase" mb="8px" display="block">
                Waiting for a ticket key
              </Text>
              <Text fontFamily="body" fontSize="12px" color={colors.text} lineHeight="1.6" whiteSpace="pre-wrap" wordBreak="break-word">
                {ticket.held_reason}
              </Text>
            </Box>
          )}

          {/* Done, but no reviewer reached a verdict: the whole reason, unclamped. */}
          {notReviewed(ticket) && (
            <Box bg={colors.warnLight} borderRadius="8px" p="12px" border={`1px solid ${colors.warn}`} role="status">
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.warn} textTransform="uppercase" mb="8px" display="block">
                Done — not reviewed
              </Text>
              <Text fontFamily="body" fontSize="12px" color={colors.text} lineHeight="1.6" whiteSpace="pre-wrap" wordBreak="break-word">
                {ticket.review_note}
              </Text>
              <Text fontFamily="body" fontSize="11px" color={colors.muted} lineHeight="1.5" mt="6px">
                {whereTheWorkIs(ticket)} No agent reviewed it.
              </Text>
            </Box>
          )}

          {/* Prerequisites Card */}
          {ticket.prerequisites.length > 0 && (
            <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
                Prerequisites
              </Text>
              <Flex gap="6px" wrap="wrap">
                {ticket.prerequisites.map(p => (
                  <Text key={p} fontFamily="mono" fontSize="12px" px="6px" py="2px" borderRadius="4px" bg={colors.cardBg} color={colors.text} border={`1px solid ${colors.border}`}>
                    {p}
                  </Text>
                ))}
              </Flex>
            </Box>
          )}

          {/* Branch Card */}
          {ticket.runner_branch && (
            <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
                Branch
              </Text>
              <Text fontFamily="mono" fontSize="12px" color={colors.accent}
                px="8px" py="4px" borderRadius="5px" bg={colors.cardBg} border={`1px solid ${colors.border}`}
                wordBreak="break-all" display="inline-block" maxW="100%">
                {ticket.runner_branch}
              </Text>
            </Box>
          )}

          {ticket.pr_url && (
            <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
                Pull request
              </Text>
              <Link href={ticket.pr_url} target="_blank" rel="noreferrer" fontFamily="mono" fontSize="12px" fontWeight={600} color={colors.accent}>
                {prLabel(ticket.pr_url)} ↗
              </Link>
              {ticket.delivery_state === 'delivered' && ticket.delivery_note && (
                <Text textStyle="bodySmall" color="fg.default" mt="8px">
                  {ticket.delivery_note}{' '}
                  <Link href={WORKSPACE_NAMING_HREF} color="accent.solid">
                    Open workspace settings
                  </Link>
                </Text>
              )}
            </Box>
          )}

          {/* Context used Card — what the run got, not what the tab stores. */}
          <ContextUsedCard ticket={ticket} projectId={projectId} />

          {/* What to do Card */}
          <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
            <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
              What to do
            </Text>
            <Text fontFamily="body" fontSize="12px" color={colors.text} lineHeight="1.6" whiteSpace="pre-wrap">
              {ticket.what_to_do}
            </Text>
          </Box>

          {/* Acceptance Criteria Card */}
          {ticket.acceptance_criteria.length > 0 && (
            <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
                Acceptance Criteria
              </Text>
              <Flex flexDir="column" gap="6px">
                {ticket.acceptance_criteria.map((c, i) => (
                  <Flex key={i} align="flex-start" gap="8px">
                    <Box w="10px" h="10px" borderRadius="2px" border={`1px solid ${colors.border}`} flexShrink={0} mt="2px" />
                    <Text fontFamily="body" fontSize="12px" color={colors.text} lineHeight="1.6" flex="1">{c}</Text>
                  </Flex>
                ))}
              </Flex>
            </Box>
          )}

          {/* Notes Card */}
          {ticket.notes && (
            <Box bg={colors.sectionBg} borderRadius="8px" p="12px" border={`1px solid ${colors.border}`}>
              <Text fontFamily="body" fontSize="11px" fontWeight={700} letterSpacing="0.09em" color={colors.text} textTransform="uppercase" mb="8px" display="block">
                Notes
              </Text>
              <Text fontFamily="body" fontSize="12px" color={colors.text} lineHeight="1.6" whiteSpace="pre-wrap">
                {ticket.notes}
              </Text>
            </Box>
          )}

        </Flex>
      </Box>

      {/* Edit modal */}
      {editModalOpen && (
        <EditTicketModal
          ticket={ticket}
          projectId={projectId}
          onClose={() => setEditModalOpen(false)}
          onSaved={(updatedTicket) => setTicket(updatedTicket)}
        />
      )}
    </Box>
  )
}
