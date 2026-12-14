import { useEffect, useState } from 'react'
import { Box, Button, Flex, SegmentedControl, Skeleton, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentUsageReport, LocalAgent } from '../../../../services/agentsLocalTypes'
import { extractError } from '../../../../utils/apiError'
import { DailyChart } from './DailyChart'
import { Breakdowns, RecentRuns } from './Tables'
import { Tile } from './parts'
import { compact, cost } from './format'

const RANGES = [7, 30, 90].map(d => ({ value: String(d), label: `${d} days` }))
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone
const TILES = { display: 'flex', flexWrap: 'wrap', columnGap: '48px', rowGap: '16px' } as const

export function UsageView({ agent, onOpen, onRun }: { agent: LocalAgent; onOpen: (session: number) => void; onRun: (turn: number) => void }) {
  const [days, setDays] = useState(7)
  const [report, setReport] = useState<AgentUsageReport | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let current = true
    setReport(null)
    setError('')
    service.usage(agent.id, days, TZ)
      .then(r => { if (current) setReport(r) })
      .catch(e => { if (current) setError(extractError(e, 'Could not read the usage.')) })
    return () => { current = false }
  }, [agent.id, days, attempt])
  return <Box flex="1" minH="0" overflowY="auto" position="relative" px="32px" pt="20px" pb="32px">
    <Flex direction="column" gap="28px" maxW="1040px">
      <Flex align="center" gap="12px">
        <Text as="h2" fontSize="15px" fontWeight={600} flex="1">Usage</Text>
        <SegmentedControl size="sm" semantics="radio" aria-label="Range" items={RANGES} value={String(days)} onChange={v => setDays(Number(v))} />
      </Flex>
      {error && <Flex role="alert" align="center" gap="10px" p="12px 14px" borderWidth="1px" borderColor="danger.solid/30" bg="danger.subtle"
        borderRadius="10px" fontSize="13px" color="danger.solid"><TriangleAlert size={16} /><Text flex="1">{error}</Text>
        <Button size="sm" variant="outline" onClick={() => setAttempt(a => a + 1)}>Try again</Button></Flex>}
      {!report && !error && <Flex direction="column" gap="14px" aria-busy="true">
        <Box {...TILES}>{[0, 1, 2, 3].map(i => <Skeleton key={i} h="56px" w="120px" borderRadius="8px" />)}</Box>
        <Skeleton h="230px" borderRadius="10px" />
      </Flex>}
      {report && (report.totals.runs === 0
        ? <Flex direction="column" gap="4px" py="40px" align="center">
          <Text fontSize="16px" fontWeight={600}>No runs in the last {days} days</Text>
          <Text fontSize="13.5px" color="fg.muted">Usage appears here once {agent.name} finishes a run.</Text>
        </Flex>
        : <>
          <Box {...TILES}>
            <Tile label="Total cost" value={cost(report.totals.cost_usd)}
              note={report.totals.unpriced_runs ? `${report.totals.unpriced_runs} unpriced, not counted` : undefined} />
            <Tile label="Runs" value={String(report.totals.runs)} note={report.totals.failed ? `${report.totals.failed} failed` : 'None failed'}
              tone={report.totals.failed ? 'danger.solid' : undefined} />
            <Tile label="Cost per run" value={cost(report.per_run.cost_usd)} note="Priced runs only" />
            <Tile label="Tokens per run" value={compact(report.per_run.tokens)} note={`${compact(report.totals.cached_input_tokens)} cached in total`} />
          </Box>
          <DailyChart daily={report.daily} />
          <Breakdowns report={report} />
          <RecentRuns runs={report.recent} onOpen={r => r.turn_id ? onRun(r.turn_id) : onOpen(r.session)} />
        </>)}
    </Flex>
  </Box>
}
