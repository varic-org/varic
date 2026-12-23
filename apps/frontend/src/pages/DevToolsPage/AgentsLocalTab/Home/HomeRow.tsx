// One agent on Home, as a sentence: its name, what starts it and what it does, how its last run
// went (or what it is doing now), its last 7 days, and whether it needs you.
import { useId } from 'react'
import { Badge, Box, Button, Flex, Text } from '@varic/ui'
import { ChevronRight } from '@varic/ui/icons'
import type { AgentTurn, AgentUsageReport } from '../../../../services/agentsLocalTypes'
import type { HomeFlag } from '../homeRows'
import { week } from '../homeRows'
import { DayBars } from '../Activity/HealthStrip'
import { StatusDot } from '../AgentRailRow'
import { NEEDS_APPROVAL } from '../runRows'
import { stamp } from '../triggerPresentation'

export interface HomeRowData {
  name: string
  builtIn?: boolean
  /** What it is for, when Varic made it for one job. */
  label?: string
  /** "what starts it · what it does"; absent for a team row read through the shell. */
  when?: string
  does?: string
  outcome: string
  working: number
  last: Pick<AgentTurn, 'status' | 'started_at' | 'ended_at'> | null
  flag: HomeFlag | null
  /** Undefined: not read for this row (a team row on the app). */
  usage?: AgentUsageReport | null
}

const STATUS = { running: 'Working', queued: 'Queued', failed: 'Failed', done: 'Done', cancelled: 'Stopped' } as const

export function HomeRow({ row, onOpen }: { row: HomeRowData; onOpen: () => void }) {
  const status = row.working ? 'running' : row.last?.status
  const stats = week(row.usage)
  const time = row.last ? stamp(row.last.ended_at ?? row.last.started_at) : 'Never run'
  const tone = row.working ? 'accent.solid' : row.flag ? `${row.flag.tone}.solid` : 'fg.muted'
  const waiting = row.flag?.label === NEEDS_APPROVAL
  const said = waiting ? NEEDS_APPROVAL : row.working > 1 ? `${row.working} working` : status ? STATUS[status] : 'Idle'
  const about = useId()
  // Named short (its name, state and flag); the rest is its description.
  return <Button variant="ghost" onClick={onOpen} aria-label={[`${row.name}${row.builtIn ? ' Built in' : ''}`, said, !waiting && row.flag?.label].filter(Boolean).join(' · ')} aria-describedby={about} h="auto" w="100%" display="grid" gridTemplateColumns="8px minmax(0, 1fr) 110px 96px 16px"
    columnGap="16px" alignItems="center" px="12px" py="12px" borderWidth="0" borderTopWidth="1px" borderColor="border.subtle" borderRadius="0"
    textAlign="left" fontWeight="normal" whiteSpace="normal" boxShadow={row.flag ? `inset 2px 0 0 var(--chakra-colors-${row.flag.tone}-solid)` : undefined}>
    <StatusDot status={status} waiting={waiting} />
    <Box minW="0" id={about}>
      <Flex align="center" gap="8px" minW="0">
        <Text fontSize="14px" fontWeight={600} truncate>{row.name}</Text>
        {row.builtIn && <Text as="span" fontSize="11px" fontWeight={500} color="fg.muted">Built in</Text>}
        {row.label && <Badge size="sm">{row.label}</Badge>}
        {row.flag && !waiting && <Badge tone={row.flag.tone} size="sm">{row.flag.label}</Badge>}
      </Flex>
      {row.when && <Text fontSize="15px" lineHeight="1.4" mt="3px" truncate><Text as="span" fontWeight={600}>{row.when}</Text>
        {row.does && <Text as="span" color={row.does === 'no instructions yet' ? 'fg.muted' : undefined}> · {row.does}</Text>}</Text>}
      <Text fontSize="12.5px" mt="2px" truncate color={tone}>{row.outcome}</Text>
    </Box>
    <Flex align="center" gap="8px" justify="flex-end" title={stats?.tip}>
      {stats && <><DayBars days={stats.days} h={20} w={5} /><Text fontSize="12.5px" fontWeight={600} fontVariantNumeric="tabular-nums">{stats.pct}</Text></>}
    </Flex>
    <Box textAlign="right" minW="0">
      <Text fontSize="12.5px" fontWeight={600} color={status === 'failed' ? 'danger.solid' : status === 'running' ? 'accent.solid' : 'fg.muted'}>
        {said}</Text>
      <Text fontSize="12px" color="fg.subtle" truncate>{time}</Text>
    </Box>
    <Box color="fg.subtle"><ChevronRight size={14} /></Box>
  </Button>
}
