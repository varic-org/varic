import { Box, Button, Text } from '@varic/ui'
import type { AgentUsageReport, UsageBucket } from '../../../../services/agentsLocalTypes'
import { StatusDot } from '../AgentRailRow'
import { sourceLabel } from '../threadParts'
import { when } from '../turnPresentation'
import { Panel } from './parts'
import { compact, cost } from './format'

const NUM = { textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontSize: '13px' } as const
const HEAD = { fontSize: '11px', fontWeight: 600, color: 'fg.muted', textAlign: 'right' } as const
const ROW = { display: 'grid', columnGap: '14px', alignItems: 'center', py: '8px', borderTopWidth: '1px', borderColor: 'border.subtle' } as const

function Breakdown({ title, rows }: { title: string; rows: (UsageBucket & { key: string })[] }) {
  const cols = 'minmax(0, 1fr) 64px 44px 56px'
  return <Panel title={title}>
    <Box display="grid" gridTemplateColumns={cols} columnGap="14px" pb="6px">
      <Box />{['Cost', 'Runs', 'Tokens'].map(h => <Text key={h} {...HEAD}>{h}</Text>)}
    </Box>
    {rows.map(r => <Box key={r.key} {...ROW} gridTemplateColumns={cols}>
      <Text fontSize="13px" truncate title={r.key}>{r.key}</Text>
      <Text {...NUM}>{cost(r.cost_usd)}</Text><Text {...NUM} color="fg.muted">{r.runs}</Text><Text {...NUM} color="fg.muted">{compact(r.tokens)}</Text>
    </Box>)}
  </Panel>
}

export function Breakdowns({ report }: { report: AgentUsageReport }) {
  return <Box display="grid" gridTemplateColumns={{ base: '1fr', lg: '1fr 1fr' }} gap="32px">
    <Breakdown title="By model" rows={report.by_model.map(r => ({ ...r, key: r.model || 'Unknown' }))} />
    <Breakdown title="By source" rows={report.by_source.map(r => ({ ...r, key: SOURCE[r.source] ?? r.source }))} />
  </Box>
}

const SOURCE: Record<string, string> = { ui: 'You', cli: 'CLI', trigger: 'Triggers and Slack', review: 'Reviews' }

/** Each recent run as a row that opens it: who started it, its model, tokens, cost and when. */
export function RecentRuns({ runs, onOpen }: { runs: AgentUsageReport['recent']; onOpen: (run: AgentUsageReport['recent'][number]) => void }) {
  const cols = '8px minmax(80px, 0.8fr) minmax(0, 1.6fr) 60px 64px 72px'
  return <Panel title="Recent runs">
    {runs.map(r => <Button key={`${r.turn_id}-${r.ended_at}`} variant="ghost" {...ROW} gridTemplateColumns={cols} w="100%" h="auto" minH="0"
      py="9px" px="12px" borderRadius="8px" fontWeight="normal" textAlign="left" justifyItems="stretch"
      disabled={!r.turn_id && !r.chat_exists} title={r.turn_id || r.chat_exists ? 'Open this run' : 'This chat was deleted'} onClick={() => onOpen(r)}
      _disabled={{ opacity: 1, cursor: 'default' }}>
      <StatusDot status={r.status === 'failed' ? 'failed' : undefined} done={r.status === 'done'} />
      <Text fontSize="13px" fontWeight={500} truncate>{sourceLabel(r.source, '')}</Text>
      <Text fontSize="13px" color="fg.muted" truncate title={r.model}>{r.model || 'Unknown model'}</Text>
      <Text {...NUM} color="fg.muted">{compact(r.input_tokens + r.output_tokens)}</Text>
      <Text {...NUM} title={r.cost_usd === null ? 'No price known for this model' : undefined}>{cost(r.cost_usd)}</Text>
      <Text {...NUM} color="fg.muted">{when(r.ended_at)}</Text>
    </Button>)}
  </Panel>
}
