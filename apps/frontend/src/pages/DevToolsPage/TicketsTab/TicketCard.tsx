import { useState } from 'react'
import { Box, Flex, Text, colors } from '../../../design-system'
import { Button, Link, Tooltip } from '@varic/ui'
import { COPY, costLabel } from '../../../components/ClaudeAccess/claudeAccess'
import type { CostBasis } from '../../../components/ClaudeAccess/claudeAccess'
import type { TicketRow } from '../../../services/devtoolsService'
import TypeBadge from '../TypeBadge'
import StatusBadge from '../StatusBadge'
import { prLabel } from '../WorkflowsTab/nodeLogFormat'
import { canStop, deliveryFailed, notReviewed, stopState, usage } from './utils'
import { DeliveryFailureSummary } from './DeliveryFailureSummary'
import { failureFace } from './deliveryFailure'
import type { DeliveryContext } from './deliveryFailure'

export function TicketCard({ ticket, selected, onClick, runEligible, runSelected, onToggleRun, onDelete, onStop, stopping, delivery, costBasis: projectBasis }: { ticket: TicketRow; selected: boolean; onClick: () => void; runEligible: boolean; runSelected: boolean; onToggleRun: () => void; onDelete: (id: string) => void; onStop: (id: string) => void; stopping: boolean; delivery: DeliveryContext; costBasis: CostBasis }) {
  const stopFace = stopState(ticket, stopping)
  // The run's own answer; the project's choice only where the run did not say.
  const costBasis = ticket.cost_basis || projectBasis
  const used = usage(ticket)
  const [deleteConfirming, setDeleteConfirming] = useState(false)
  // A finished card recedes; one whose work was never delivered still needs a person.
  // Dimmed means settled. Work that was not delivered, or not reviewed, still has something to say.
  const isDone       = ticket.status === 'done' && !deliveryFailed(ticket) && !notReviewed(ticket)
  const isInProgress = ticket.status === 'in_progress'
  const isBlocked    = ticket.status === 'blocked'
  const isQueued     = ticket.status === 'queued'

  const borderColor = selected
    ? colors.accent
    : isInProgress ? `${colors.inProgressText}66`
    : isQueued     ? '#7C9EE866'
    : isBlocked    ? `${colors.riskOff}55`
    : colors.border

  const firstLine = ticket.what_to_do
    ? ticket.what_to_do.split('\n').find(l => l.trim())?.replace(/^#+\s*/, '') ?? ''
    : ''

  const stop = (e: React.SyntheticEvent) => e.stopPropagation()

  const handleDeleteClick = (e: React.SyntheticEvent) => {
    stop(e)
    setDeleteConfirming(true)
  }

  const handleConfirmDelete = (e: React.SyntheticEvent) => {
    stop(e)
    setDeleteConfirming(false)
    onDelete(ticket.id)
  }

  const handleCancelDelete = (e: React.SyntheticEvent) => {
    stop(e)
    setDeleteConfirming(false)
  }

  return (
    <Box
      className="dt-ticket-card"
      bg={colors.cardBg}
      border={`1px solid ${borderColor}`}
      borderRadius="7px"
      px="11px"
      py="9px"
      cursor="pointer"
      mb="7px"
      opacity={isDone ? 0.35 : 1}
      onClick={onClick}
      _hover={{ bg: colors.rowHover }}
      style={{
        boxShadow: selected ? `0 0 0 1px ${colors.accent}33` : 'none',
        transition: 'border-color 0.1s',
        borderLeft: runSelected ? `3px solid ${colors.accent}` : undefined,
        paddingLeft: runSelected ? '8px' : undefined,
      }}
    >
      <Flex align="center" justify="space-between" mb="5px" gap="6px">
        <Flex align="center" gap="6px" minW={0}>
          {runEligible && (
            <div
              className={`dt-checkbox${runSelected ? ' dt-checkbox-on' : ''}`}
              role="checkbox"
              aria-checked={runSelected}
              aria-label={`Select ${ticket.id} for run`}
              tabIndex={0}
              onClick={e => { stop(e); onToggleRun() }}
              onMouseDown={stop}
              onKeyDown={e => {
                if (e.key === ' ' || e.key === 'Enter') { stop(e); e.preventDefault(); onToggleRun() }
              }}
              // eslint-disable-next-line react/forbid-dom-props -- inline style must out-specify the .dt-checkbox stylesheet hover rules (opacity intentionally omitted here so CSS can drive reveal-on-hover)
              style={{
                width: '16px',
                height: '16px',
                borderRadius: '4px',
                flexShrink: 0,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                cursor: 'pointer',
                // opacity is driven entirely by CSS (.dt-checkbox / hover /
                // focus-visible / .dt-checkbox-on) — setting it inline here
                // would beat the stylesheet's :hover rule and the checkbox
                // could never reveal on hover.
                border: runSelected ? `1px solid ${colors.accent}` : `1px solid ${colors.muted}`,
                background: runSelected ? colors.accent : 'transparent',
                transition: 'opacity 0.12s, border-color 0.12s',
              }}
            >
              {runSelected && (
                <svg width="10" height="10" viewBox="0 0 14 14" fill="none" stroke={colors.bg} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="2.5,7.5 5.5,10.5 11.5,3.5" />
                </svg>
              )}
            </div>
          )}
          <Text fontFamily="mono" fontSize="11px" fontWeight={700} color={colors.accent}>
            {ticket.id}
          </Text>
        </Flex>
        {deleteConfirming ? (
          <Flex align="center" gap="4px" flexShrink={0}>
            <Text fontFamily="body" fontSize="10px" color={colors.muted}>
              Delete?
            </Text>
            <Button
              onClick={handleConfirmDelete}
              fontFamily="body"
              fontSize="9px"
              fontWeight={600}
              h="auto"
              minH="auto"
              px="6px"
              py="2px"
              borderRadius="3px"
              border="none"
              bg={colors.riskOff}
              color={colors.bg}
              _hover={{ opacity: 1 }}
            >
              Confirm
            </Button>
            <Button
              onClick={handleCancelDelete}
              fontFamily="body"
              fontSize="9px"
              fontWeight={600}
              h="auto"
              minH="auto"
              px="6px"
              py="2px"
              borderRadius="3px"
              border={`1px solid ${colors.border}`}
              bg="transparent"
              color={colors.muted}
              _hover={{ bg: 'transparent' }}
            >
              Cancel
            </Button>
          </Flex>
        ) : (
          <Flex align="center" gap="6px" flexShrink={0}>
            <TypeBadge type={ticket.type} />
            {canStop(ticket) && (
              <Button
                onClick={e => { stop(e); onStop(ticket.id) }}
                disabled={stopFace.busy}
                title="Stop this ticket's run"
                fontFamily="body"
                fontSize="9px"
                fontWeight={600}
                h="auto"
                minH="auto"
                px="6px"
                py="2px"
                borderRadius="3px"
                border={`1px solid ${colors.border}`}
                bg="transparent"
                color={colors.text}
                opacity={stopFace.busy ? 0.6 : 1}
                _disabled={{ opacity: 0.6 }}
                _hover={{ bg: 'transparent' }}
              >
                {stopFace.label}
              </Button>
            )}
            <Button
              onClick={handleDeleteClick}
              title="Delete ticket"
              bg="none"
              border="none"
              color={colors.muted}
              h="auto"
              minH="auto"
              px="4px"
              py="2px"
              display="flex"
              alignItems="center"
              justifyContent="center"
              lineHeight={1}
              transition="color 0.15s"
              _hover={{ color: colors.riskOff }}
            >
              <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="2,2 14,14" /><polyline points="14,2 2,14" />
              </svg>
            </Button>
          </Flex>
        )}
      </Flex>
      {/* The column IS the status, so the badge stays only for `queued` — the sub-state
          that shares the In Progress column and must never read as already running.
          domain_tag is a computed, display-only hint (§2.3): never editable, never a column. */}
      {(isQueued || ticket.domain_tag) && (
        <Flex align="center" gap="5px" mb="5px">
          {isQueued && <StatusBadge status="queued" />}
          {ticket.domain_tag && (
            <Text fontFamily="mono" fontSize="9px"
              px="5px" py="1px" borderRadius="3px"
              bg={colors.sectionBg} color={colors.muted} border={`1px solid ${colors.border}`}>
              {ticket.domain_tag}
            </Text>
          )}
        </Flex>
      )}
      {firstLine && (
        <Text
          fontFamily="body"
          fontSize="11px"
          color={colors.muted}
          lineHeight="1.4"
          overflow="hidden"
          display="-webkit-box"
          css={{ WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}
        >
          {firstLine}
        </Text>
      )}
      {ticket.prerequisites.length > 0 && (
        <Flex gap="4px" mt="6px" wrap="wrap">
          {ticket.prerequisites.map(p => (
            <Text key={p} fontFamily="mono" fontSize="9px"
              px="5px" py="1px" borderRadius="3px"
              bg={colors.sectionBg} color={colors.muted} border={`1px solid ${colors.border}`}>
              {p}
            </Text>
          ))}
        </Flex>
      )}
      {ticket.runner_branch && (
        <Flex align="center" gap="4px" mt="6px">
          <svg width="10" height="10" viewBox="0 0 16 16" fill="none" stroke={colors.muted} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="4" cy="4" r="1.5"/><circle cx="4" cy="12" r="1.5"/><circle cx="12" cy="4" r="1.5"/>
            <line x1="4" y1="5.5" x2="4" y2="10.5"/><path d="M4 5.5 Q4 8 12 8 Q12 5.5 12 5.5"/>
          </svg>
          <Text fontFamily="mono" fontSize="9px" color={colors.muted}
            overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" maxW="160px">
            {ticket.runner_branch}
          </Text>
        </Flex>
      )}
      {ticket.pr_url && (
        <Link href={ticket.pr_url} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()}
          display="inline-block" mt="6px" fontFamily="mono" fontSize="9px" fontWeight={600} color={colors.accent}>
          PR {prLabel(ticket.pr_url)} ↗
        </Link>
      )}
      {used && (
        <Flex align="center" gap="6px" mt="6px">
          {used.cost == null ? null : costBasis === 'plan' ? (
            // Not money: the accent means "you were charged this", so plan usage is drawn
            // muted, and says what the figure is to a hover and to a keyboard alike.
            <Tooltip label={COPY.costTooltip}>
              <Text fontFamily="mono" fontSize="9px" color={colors.muted} tabIndex={0}
                aria-label={`${costLabel('plan', used.cost)}. ${COPY.costTooltip}`}
                _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}>
                {costLabel('plan', used.cost)}
              </Text>
            </Tooltip>
          ) : (
            <Text fontFamily="mono" fontSize="9px" color={colors.accent}>
              ${used.cost.toFixed(4)}
            </Text>
          )}
          {used.turns && (
            <Text fontFamily="mono" fontSize="9px" color={colors.muted}>
              {used.turns}
            </Text>
          )}
        </Flex>
      )}
      {deliveryFailed(ticket) && (
        // Done is true of the WORK only. Said on the card, in the server's own sentence,
        // with the one act that fixes it: the column alone would read as shipped.
        <Box mt="6px" px="7px" py="5px" borderRadius="5px" bg={colors.riskOffLight} border={`1px solid ${colors.riskOff}`} role="status">
          <Text fontFamily="body" fontSize="10px" fontWeight={700} color={colors.riskOff}>
            Work done — not delivered
          </Text>
          <DeliveryFailureSummary
            face={failureFace(ticket, delivery.ownBranch, !delivery.userOwned)}
            serverText={ticket.delivery_server_text || ''}
            busy={delivery.busy}
            delivering={delivery.delivering}
            onRename={() => delivery.onRename(ticket.id)}
            onRetry={() => delivery.onRetry(ticket.id)}
            renameLabel={`Push ${ticket.id}'s Workstream under a different branch name`}
          />
        </Box>
      )}
      {isQueued && ticket.held_reason && (
        // Queued, and the workspace's issue-key rule keeps it from starting: said here,
        // before anyone wonders why nothing runs.
        <Box mt="6px" px="7px" py="5px" borderRadius="5px" bg={colors.warnLight} border={`1px solid ${colors.warn}`} role="status">
          <Text fontFamily="body" fontSize="10px" fontWeight={700} color={colors.warn}>Waiting for a ticket key</Text>
          <Text fontFamily="body" fontSize="10px" color={colors.text} lineHeight="1.4" mt="2px"
            overflow="hidden" display="-webkit-box" css={{ WebkitLineClamp: 3, WebkitBoxOrient: 'vertical' }}>
            {ticket.held_reason}
          </Text>
        </Box>
      )}
      {notReviewed(ticket) && (
        // Done is true of the WORK. No reviewer reached a verdict on it, and the column
        // alone would read as reviewed: said here, with the server's reason.
        <Box mt="6px" px="7px" py="5px" borderRadius="5px" bg={colors.warnLight} border={`1px solid ${colors.warn}`} role="status">
          <Text fontFamily="body" fontSize="10px" fontWeight={700} color={colors.warn}>
            Done — not reviewed
          </Text>
          <Text fontFamily="body" fontSize="10px" color={colors.text} lineHeight="1.4" mt="2px"
            overflow="hidden" display="-webkit-box" css={{ WebkitLineClamp: 3, WebkitBoxOrient: 'vertical' }}>
            {ticket.review_note}
          </Text>
        </Box>
      )}
      {ticket.last_run_note && (
        <Text
          fontFamily="body"
          fontSize="9px"
          mt="4px"
          color={ticket.last_run_note.startsWith('⚠') ? colors.riskOff : colors.muted}
          overflow="hidden"
          display="-webkit-box"
          css={{ WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}
        >
          {ticket.last_run_note}
        </Text>
      )}
    </Box>
  )
}
