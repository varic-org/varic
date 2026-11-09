import { Box, Button, Text } from '@varic/ui'
import type { AgentUsageReport, UsageBucket } from '../../../../services/agentsLocalTypes'
import { Panel } from './parts'
import { compact, cost, duration } from './format'

const NUM = { textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontSize: '13px' } as const
const HEAD = { truncate: true, fontSize: '11px', fontWeight: 600, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'fg.subtle' } as const
const ROW = { display: 'grid', columnGap: '14px', alignItems: 'center', py: '7px', borderTopWidth: '1px', borderColor: 'border.subtle' } as const

function Breakdown({ title, name, rows }: { title: string; name: string; rows: (UsageBucket & { key: string })[] }) {
  const cols = 'minmax(0, 1fr) 64px 48px 64px'
  return <Panel title={title}>
    <Box display="grid" gridTemplateColumns={cols} columnGap="14px" pb="6px">
      <Text {...HEAD}>{name}</Text>
      {['Cost', 'Runs', 'Tokens'].map(h => <Text key={h} {...HEAD} textAlign="right">{h}</Text>)}
    </Box>
    {rows.map(r => <Box key={r.key} {...ROW} gridTemplateColumns={cols}>
      <Text fontSize="13px" truncate title={r.key}>{r.key}</Text>
      <Text {...NUM}>{cost(r.cost_usd)}</Text><Text {...NUM}>{r.runs}</Text><Text {...NUM}>{compact(r.tokens)}</Text>
    </Box>)}
  </Panel>
}

export function Breakdowns({ report }: { report: AgentUsageReport }) {
  return <Box display="grid" gridTemplateColumns={{ base: '1fr', lg: '1fr 1fr' }} gap="14px">
    <Breakdown title="By model" name="Model" rows={report.by_model.map(r => ({ ...r, key: r.model || 'Unknown' }))} />
    <Breakdown title="By source" name="Source" rows={report.by_source.map(r => ({ ...r, key: SOURCE[r.source] ?? r.source }))} />
  </Box>
}

const SOURCE: Record<string, string> = { ui: 'You', cli: 'CLI', trigger: 'Triggers and Slack', review: 'Reviews' }

const STATUS_COLOR = { done: 'fg.muted', failed: 'danger.solid', cancelled: 'fg.muted' } as const

export function RecentRuns({ runs, onOpen }: { runs: AgentUsageReport['recent']; onOpen: (session: number) => void }) {
  const cols = '104px minmax(56px, 1fr) 68px 64px 64px 56px'
  return <Panel title="Recent runs">
    <Box display="grid" gridTemplateColumns={cols} columnGap="14px" pb="6px">
      <Text {...HEAD}>When</Text><Text {...HEAD}>Model</Text><Text {...HEAD}>Status</Text>
      <Text {...HEAD} textAlign="right">Tokens</Text><Text {...HEAD} textAlign="right">Cost</Text><Text {...HEAD} textAlign="right">Time</Text>
    </Box>
    {runs.map(r => <Button key={`${r.turn_id}-${r.ended_at}`} variant="ghost" display="grid" gridTemplateColumns={cols} columnGap="14px" w="100%" h="auto" minH="0"
      py="7px" px="0" borderRadius="0" borderTopWidth="1px" borderColor="border.subtle" fontWeight="normal" textAlign="left" justifyItems="stretch"
      disabled={!r.chat_exists} title={r.chat_exists ? 'Open this chat' : 'This chat was deleted'} onClick={() => onOpen(r.session)}
      _disabled={{ opacity: 1, cursor: 'default' }}>
      <Text fontSize="13px" color="fg.muted" truncate>{new Date(r.ended_at).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</Text>
      <Text fontSize="13px" truncate title={r.model}>{r.model || 'Unknown'}</Text>
      <Text fontSize="13px" color={STATUS_COLOR[r.status]}>{r.status}</Text>
      <Text {...NUM}>{compact(r.input_tokens + r.output_tokens)}</Text>
      <Text {...NUM} color={r.cost_usd === null ? 'fg.muted' : undefined} title={r.cost_usd === null ? 'No price known for this model' : undefined}>{cost(r.cost_usd)}</Text>
      <Text {...NUM} color="fg.muted">{duration(r.duration_ms)}</Text>
    </Button>)}
  </Panel>
}
