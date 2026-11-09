import { useEffect, useMemo } from 'react'
import { Box, Flex, Text, Badge, Code, Heading } from '@varic/ui'
import type { BadgeTone } from '@varic/ui'
import { ListChecks } from '@varic/ui/icons'
import RunnerPanel from './RunnerPanel'
import { EmptyState } from '../../../design-system/components/EmptyState'
import type { TicketRow } from '../../../services/devtoolsService'

interface RunnerTabProps {
  projectId: number
  tickets: TicketRow[]
  onRefresh: () => void
}

// Ticket status → badge tone/label + sort rank (running first, done last). Exhaustive
// over TicketRow['status'] so a new status is a compile error, not a silent gap.
const STATUS_META: Record<TicketRow['status'], { tone: BadgeTone; label: string; rank: number }> = {
  in_progress: { tone: 'info', label: 'Running', rank: 0 },
  queued: { tone: 'warning', label: 'Queued', rank: 1 },
  ready: { tone: 'neutral', label: 'Ready', rank: 2 },
  blocked: { tone: 'danger', label: 'Blocked', rank: 3 },
  done: { tone: 'success', label: 'Done', rank: 4 },
}

const ROW_CAP = 50

// The project-scoped Runner page (icon-rail capability). Status/controls live in
// <RunnerPanel/>; the listing below is a runner-centric view of the SAME Board ticket
// data (no new fetch path) — what this project's runner is running / queued / ran.
export default function RunnerTab({ projectId, tickets, onRefresh }: RunnerTabProps) {
  // Refresh the board data once when the tab opens so the listing is current.
  useEffect(() => { onRefresh() }, [onRefresh])

  // Active work (running/queued) floats to the top; id is a stable tiebreaker so rows
  // don't jitter between refreshes. Capped so a project with hundreds of done tickets
  // doesn't render a wall — the full history lives on the Board.
  const sorted = useMemo(
    () => [...tickets].sort(
      (a, b) => STATUS_META[a.status].rank - STATUS_META[b.status].rank || a.id.localeCompare(b.id),
    ),
    [tickets],
  )
  const shown = sorted.slice(0, ROW_CAP)
  const running = tickets.filter(t => t.status === 'in_progress').length
  const queued = tickets.filter(t => t.status === 'queued').length

  return (
    <Box h="100%" overflowY="auto" px="28px" py="20px">
      <Heading level={2} mb="16px">Your worker</Heading>
      <Box maxW="720px" display="flex" flexDirection="column" gap="20px">
        <RunnerPanel projectId={projectId} />

        {/* What the box is working through — reuses the Board's ticket data. */}
        <Box display="flex" flexDirection="column" gap="10px">
          <Flex alignItems="baseline" justifyContent="space-between" gap="10px">
            <Text textStyle="caption" fontSize="11px" color="fg.muted" textTransform="uppercase" letterSpacing="0.06em">
              Tickets
            </Text>
            <Text textStyle="caption" fontSize="11px" color="fg.muted">
              {running} running · {queued} queued · {tickets.length} total
            </Text>
          </Flex>

          {tickets.length === 0 ? (
            <EmptyState
              icon={<ListChecks size={40} strokeWidth={1.5} />}
              title="No tickets yet."
            />
          ) : (
            <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
              {shown.map((t, i) => {
                const meta = STATUS_META[t.status]
                return (
                  <Flex
                    key={t.id}
                    alignItems="center"
                    gap="10px"
                    px="12px"
                    py="10px"
                    borderTop={i === 0 ? undefined : '1px solid'}
                    borderTopColor="border.subtle"
                  >
                    <Badge tone={meta.tone} variant="subtle" size="sm" shape="pill">{meta.label}</Badge>
                    <Code textStyle="code" fontSize="12px" color="fg.default" flexShrink={0}>{t.id}</Code>
                    <Text
                      textStyle="bodySmall"
                      color="fg.muted"
                      flex="1"
                      minWidth="0"
                      overflow="hidden"
                      textOverflow="ellipsis"
                      whiteSpace="nowrap"
                    >
                      {t.what_to_do || '—'}
                    </Text>
                  </Flex>
                )
              })}
            </Box>
          )}
          {sorted.length > ROW_CAP && (
            <Text textStyle="caption" fontSize="11px" color="fg.muted">
              + {sorted.length - ROW_CAP} more on the Board
            </Text>
          )}
        </Box>
      </Box>
    </Box>
  )
}
