// Every run as a table row. It sizes to its pane, not the window: narrowest (rail and inspector open
// on a small screen) it keeps the outcome and when, with who started it under the outcome; a little
// wider who started it gets its own column; wide it adds time, tokens and cost.
import { useState } from 'react'
import { Box, Button, Text } from '@varic/ui'
import type { RunRow } from '../runRows'
import { StatusDot } from '../AgentRailRow'
import { elapsed, when } from '../turnPresentation'
import { compact, cost } from '../UsageView/format'
import { stamp } from '../triggerPresentation'

const MID = '@container (min-width: 400px)'
const WIDE = '@container (min-width: 560px)'
const GRID = { display: 'grid', columnGap: '12px', alignItems: 'center', px: '12px',
  css: { gridTemplateColumns: '8px minmax(0, 1fr) 72px',
    [MID]: { gridTemplateColumns: '8px minmax(80px, 0.9fr) minmax(0, 2fr) 72px' },
    [WIDE]: { gridTemplateColumns: '8px minmax(96px, 1fr) minmax(0, 2.2fr) 56px 84px 60px 72px' } } } as const
const BY = { display: 'none', [MID]: { display: 'block' } }
const BY_UNDER = { display: 'block', [MID]: { display: 'none' } }
const EXTRA = { display: 'none', [WIDE]: { display: 'block' } }
const HEAD = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.muted', whiteSpace: 'nowrap' } as const
const NUM = { textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontSize: '12.5px', color: 'fg.muted', whiteSpace: 'nowrap' } as const
const TONE = { failed: 'danger.solid', running: 'accent.solid' } as const

export const tokensLabel = (r: Pick<RunRow, 'input' | 'output'>) => r.input === null ? '—' : `${compact(r.input)} / ${compact(r.output ?? 0)}`

export function RunsTable({ rows, onOpen }: { rows: RunRow[]; onOpen: (id: number) => void }) {
  return <Box role="table" aria-label="Runs" css={{ containerType: 'inline-size' }}>
    <Box role="row" {...GRID} py="6px">
      <Box role="columnheader"><Text srOnly>Status</Text></Box>
      <Text role="columnheader" {...HEAD} truncate css={BY}>Started by</Text>
      <Text role="columnheader" {...HEAD} truncate>Outcome</Text>
      {['Time', 'Tokens', 'Cost'].map(h => <Text key={h} role="columnheader" {...HEAD} textAlign="right" css={EXTRA}>{h}</Text>)}
      <Text role="columnheader" {...HEAD} textAlign="right">When</Text>
    </Box>
    {rows.map(r => <Box key={r.id} role="row" {...GRID} position="relative" py="10px" borderTopWidth="1px" borderColor="border.subtle" borderRadius="8px"
      _hover={{ bg: 'bg.hover' }} _focusWithin={{ bg: 'bg.hover' }}>
      <Box role="cell"><StatusDot status={r.status === 'done' || r.status === 'cancelled' ? undefined : r.status} done={r.status === 'done'} /></Box>
      <Text role="cell" fontSize="13px" fontWeight={500} truncate title={r.by} css={BY}>{r.by}</Text>
      <Box role="cell" minW="0">
        {/* One button per row, stretched over it: the whole row opens the run. */}
        <Button variant="ghost" data-run={r.id} h="auto" minH="0" p="0" minW="0" maxW="100%" justifyContent="flex-start" fontWeight="normal" bg="transparent"
          _hover={{ bg: 'transparent' }} _after={{ content: '""', position: 'absolute', inset: 0 }} onClick={() => onOpen(r.id)}>
          <Text as="span" fontSize="13px" truncate title={r.outcome} color={TONE[r.status as keyof typeof TONE] ?? 'fg.default'}>{r.outcome}</Text>
        </Button>
        <Text fontSize="12px" color="fg.muted" truncate css={BY_UNDER}>{r.by}</Text>
      </Box>
      <Text role="cell" {...NUM} css={EXTRA}>{r.status === 'queued' ? '—' : elapsed(r.started_at, r.ended_at) || '—'}</Text>
      <Text role="cell" {...NUM} css={EXTRA}>{tokensLabel(r)}{r.cachedPct !== null && <Text as="span" srOnly>, {r.cachedPct}% cached</Text>}</Text>
      <Text role="cell" {...NUM} css={EXTRA}>{cost(r.cost)}{r.costTip && <Text as="span" srOnly>. {r.costTip}</Text>}</Text>
      <Text role="cell" {...NUM} title={stamp(r.started_at)}>{r.started_at ? when(r.started_at) : '—'}</Text>
    </Box>)}
  </Box>
}

/** Reads the page of runs below the oldest one shown. */
export function OlderRuns({ onMore }: { onMore: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const more = async () => { setBusy(true); try { await onMore() } finally { setBusy(false) } }
  return <Button data-older alignSelf="flex-start" size="sm" variant="outline" aria-disabled={busy || undefined}
    onClick={() => { if (!busy) void more() }}>{busy ? 'Loading older runs…' : 'Show older runs'}</Button>
}
