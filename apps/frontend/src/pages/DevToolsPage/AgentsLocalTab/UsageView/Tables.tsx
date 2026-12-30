import type { ReactNode } from 'react'
import { Badge, Box, Button, Flex, Text } from '@varic/ui'
import type { AgentUsageReport, UsageBucket } from '../../../../services/agentsLocalTypes'
import { StatusDot } from '../AgentRailRow'
import { when } from '../turnPresentation'
import { Panel } from './parts'
import { compact, cost } from './format'
import { viaLabel } from '../../../../utils/personVia'

const NUM = { textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontSize: '13px' } as const
const HEAD = { fontSize: '11px', fontWeight: 600, color: 'fg.muted', textAlign: 'right' } as const
const ROW = { display: 'grid', columnGap: '14px', alignItems: 'center', py: '8px', borderTopWidth: '1px', borderColor: 'border.subtle' } as const

function Breakdown({ title, rows }: { title: string; rows: (UsageBucket & { key: string; hint?: string; tag?: ReactNode })[] }) {
  const cols = 'minmax(0, 1fr) 64px 44px 56px'
  return <Panel title={title}>
    <Box display="grid" gridTemplateColumns={cols} columnGap="14px" pb="6px">
      <Box />{['Cost', 'Runs', 'Tokens'].map(h => <Text key={h} {...HEAD}>{h}</Text>)}
    </Box>
    {rows.map((r, i) => <Box key={`${i}-${r.key}`} {...ROW} gridTemplateColumns={cols}>
      <Flex align="center" gap="6px" minW="0">
        <Text fontSize="13px" truncate title={r.hint || r.key}>{r.key}</Text>
        {r.tag}
      </Flex>
      <Text {...NUM}>{cost(r.cost_usd)}</Text><Text {...NUM} color="fg.muted">{r.runs}</Text><Text {...NUM} color="fg.muted">{compact(r.tokens)}</Text>
    </Box>)}
  </Panel>
}

export function Breakdowns({ report }: { report: AgentUsageReport }) {
  return <Box display="grid" gridTemplateColumns="repeat(auto-fit, minmax(min(100%, 320px), 1fr))" gap="32px">
    <Breakdown title="By model" rows={report.by_model.map(r => ({ ...r, key: r.model || 'Unknown' }))} />
    <Breakdown title="By source" rows={report.by_source.map(r => ({ ...r, key: SOURCE[r.source] ?? r.source }))} />
    <Breakdown title="By person" rows={(report.by_person ?? []).map(r => ({ ...r, key: r.person, hint: r.email, tag: r.kind === 'outside' ? <OutsideTag via={r.via} vouched={r.vouched} /> : null }))} />
  </Box>
}

/** Marks an outside person's row: the channel they asked from, and that they have no account. */
function OutsideTag({ via, vouched }: { via: string; vouched: boolean }) {
  return <>
    <Badge tone="neutral" variant="subtle" flexShrink={0}>{viaLabel(via)}</Badge>
    <Text fontSize="12px" color="fg.muted" whiteSpace="nowrap" flexShrink={0}>{vouched ? 'No account' : 'Not verified'}</Text>
  </>
}

const SOURCE: Record<string, string> = { ui: 'You', cli: 'CLI', trigger: 'Triggers and Slack', review: 'Reviews' }

/** The newest runs as rows that open them: status, who started it, what it came to, cost and when. */
export const RECENT_SHOWN = 5

export function RecentRuns({ runs, onOpen }: { runs: AgentUsageReport['recent']; onOpen: (run: AgentUsageReport['recent'][number]) => void }) {
  const cols = '8px minmax(0, 1fr) minmax(0, 1fr) 64px 72px'
  return <Panel title="Recent runs">
    {runs.slice(0, RECENT_SHOWN).map(r => <Button key={`${r.turn_id}-${r.ended_at}`} variant="ghost" {...ROW} gridTemplateColumns={cols} w="100%" h="auto" minH="0"
      py="9px" px="12px" borderRadius="8px" fontWeight="normal" textAlign="left" justifyItems="stretch"
      disabled={!r.turn_id && !r.chat_exists} title={r.turn_id || r.chat_exists ? 'Open this run' : 'This chat was deleted'} onClick={() => onOpen(r)}
      _disabled={{ opacity: 1, cursor: 'default' }}>
      <StatusDot status={r.status === 'failed' ? 'failed' : undefined} done={r.status === 'done'} />
      <Text fontSize="13px" fontWeight={500} truncate title={r.started_by}>{r.started_by}</Text>
      <Text fontSize="13px" color="fg.muted" truncate title={r.outcome}>{r.outcome || '—'}</Text>
      <Text {...NUM} title={r.cost_usd === null ? 'No price known for this model' : undefined}>{cost(r.cost_usd)}</Text>
      <Text {...NUM} color="fg.muted">{when(r.ended_at)}</Text>
    </Button>)}
  </Panel>
}
