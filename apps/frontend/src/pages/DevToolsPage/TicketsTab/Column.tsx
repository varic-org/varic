import { Box, Flex, Text, colors } from '../../../design-system'
import { Button } from '@varic/ui'
import { Inbox } from '@varic/ui/icons'
import { EmptyState } from '../../../design-system/components/EmptyState'
import type { TicketRow } from '../../../services/devtoolsService'
import { TicketCard } from './TicketCard'
import { STATUS_LABELS, sortTickets, isRunEligible, type BoardStatus } from './utils'
import type { CostBasis } from '../../../components/ClaudeAccess/claudeAccess'

export function Column({ status, tickets, selectedId, onSelect, onAdd, runSelected, onToggleRun, onDelete, onStop, stopping, onRetryDelivery, delivering, costBasis }: {
  status: BoardStatus
  tickets: TicketRow[]
  selectedId: string | null
  onSelect: (t: TicketRow) => void
  /** Ready-column only: new tickets are created ready, so Add anywhere else would lie. */
  onAdd?: () => void
  runSelected: Set<string>
  onToggleRun: (id: string) => void
  onDelete: (id: string) => void
  onStop: (id: string) => void
  /** Tickets whose Stop was pressed in this window and has not come back yet. */
  stopping: Set<string>
  onRetryDelivery: (id: string) => void
  delivering: boolean
  costBasis: CostBasis
}) {
  const sorted = sortTickets(tickets)

  return (
    <Box flex="1 1 0" minW="180px" borderRight={`1px solid ${colors.border}`} display="flex" flexDir="column" h="100%">
      {/* Header */}
      <Flex align="center" justify="space-between" gap="8px"
        px="10px" pt="11px" pb="9px" borderBottom={`1px solid ${colors.border}`} bg={colors.headerBg} flexShrink={0}>
        <Text fontFamily="body" fontSize="12.5px" fontWeight={700} color={colors.text} minW={0} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
          {STATUS_LABELS[status]}
        </Text>
        <Text fontFamily="mono" fontSize="10px" color={colors.muted} flexShrink={0}>
          {sorted.length}
        </Text>
      </Flex>

      {/* Cards */}
      <Box flex="1" overflowY="auto" px="7px" pt="8px" pb="4px">
        {sorted.length === 0 && (
          <EmptyState compact icon={<Inbox size={28} strokeWidth={1.5} />} title="no tickets" />
        )}
        {sorted.map(t => (
          <TicketCard
            key={t.id}
            ticket={t}
            selected={selectedId === t.id}
            onClick={() => onSelect(t)}
            runEligible={isRunEligible(t)}
            runSelected={runSelected.has(t.id)}
            onToggleRun={() => onToggleRun(t.id)}
            onDelete={onDelete}
            onStop={onStop}
            stopping={stopping.has(t.id)}
            onRetryDelivery={onRetryDelivery}
            delivering={delivering}
            costBasis={costBasis}
          />
        ))}
      </Box>

      {/* Add */}
      {onAdd && (
        <Box px="7px" py="8px" borderTop={`1px solid ${colors.border}`} flexShrink={0}>
          <Button
            onClick={onAdd}
            w="100%"
            h="auto"
            minH="auto"
            fontFamily="body"
            fontSize="11px"
            fontWeight={600}
            p="5px"
            borderRadius="6px"
            border={`1px dashed ${colors.border}`}
            bg="transparent"
            color={colors.muted}
            _hover={{ bg: 'transparent' }}
          >
            + Add ticket
          </Button>
        </Box>
      )}
    </Box>
  )
}
