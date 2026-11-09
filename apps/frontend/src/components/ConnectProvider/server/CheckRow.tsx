// One check, the AgentsLocalTab/StepRow pattern: a ghost-button header (chevron, name,
// reason line, chip) that opens the evidence — what was sent, what came back, how long it
// took. The evidence is redacted and capped server-side; nothing here reads a header.
import { Box, Button, Grid, StatusBadge, Text } from '@varic/ui'
import { Check, ChevronDown, ChevronRight, Circle, X } from '@varic/ui/icons'
import type { CheckRow as Row } from '../../../services/endpointTypes'
import { Spin as Spinner } from '../rowParts'
import { bucket, chip } from './endpointChecks'

const CODE = { as: 'pre', m: 0, p: '10px 12px', bg: 'bg.hover', borderWidth: '1px', borderColor: 'border.default', borderRadius: '8px',
  fontFamily: 'mono', fontSize: '12px', lineHeight: 1.55, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxH: '320px', overflowY: 'auto' } as const
const SECTION = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const
const FEATURES: Record<string, string> = { C: 'Chat', A: 'Agents', W: 'Workflows', K: 'Coding agent', X: 'Extension' }
const HIDDEN = { position: 'absolute', w: '1px', h: '1px', overflow: 'hidden', clip: 'rect(0 0 0 0)' } as const

const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`

interface CheckRowProps {
  row: Row
  /** Unique per rendering: a row can appear in "Must fix" and in "Show all". */
  domId: string
  open: boolean
  onToggle: () => void
  /** Reason lines under the name — on for non-passed rows (Variant D). */
  reasonLine?: boolean
  /** A row of the stored summary: no evidence to show. */
  summaryOnly?: boolean
}

/** A check that has not finished: the same grid, nothing to open. */
export function PendingRow({ title, running }: { title: string; running: boolean }) {
  return <Box display="grid" gridTemplateColumns="14px minmax(0,1fr) auto" gap="8px" minH="36px" px="8px" py="6px"
    alignItems="center" borderBottom="1px solid" borderColor="border.subtle">
    <Box />
    <Text fontSize="13px" fontWeight={500} color="fg.muted" truncate>{title}</Text>
    <Box display="flex" alignItems="center" gap="6px">
      {running ? <Spinner /> : <Circle size={10} />}
      <Text textStyle="caption" color="fg.muted">{running ? 'Checking' : 'Waiting'}</Text>
    </Box>
  </Box>
}

export function CheckRow({ row, domId, open, onToggle, reasonLine = true, summaryOnly = false }: CheckRowProps) {
  const { label, tone } = chip(row)
  const kind = bucket(row)
  const reasonColor = kind === 'block' ? 'danger.solid' : kind === 'warn' ? 'warning.solid' : 'fg.default'
  const used = row.features.split('').map(f => FEATURES[f]).filter(Boolean).join(', ')
  const showReason = reasonLine && row.status !== 'passed' && !!row.reason
  return <Box borderBottom="1px solid" borderColor="border.subtle">
    <Button variant="ghost" onClick={onToggle} aria-expanded={open} aria-controls={`${domId}-detail`} id={domId}
      display="grid" w="100%" h="auto" minH="36px" gridTemplateColumns="14px minmax(0,1fr) auto" alignItems="center"
      gap="8px" px="8px" py="6px" borderRadius="6px" textAlign="left" fontWeight="normal"
      bg={open ? 'bg.subtle' : undefined} _hover={{ bg: 'bg.subtle' }}>
      <Box color="fg.muted">{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</Box>
      <Box minW="0">
        <Text fontSize="13px" fontWeight={500} truncate>{row.title}</Text>
        {showReason && <Text textStyle="caption" color="fg.muted" whiteSpace="normal">{row.reason}</Text>}
      </Box>
      <StatusBadge label={label} tone={tone} />
    </Button>
    {open && <Grid id={`${domId}-detail`} role="region" aria-labelledby={domId} gap="8px" m="4px 0 12px 30px">
      {row.reason && <Text fontSize="13px" fontWeight={500} color={reasonColor}>{row.reason}</Text>}
      {row.note && <Text fontSize="13px">{row.note}</Text>}
      {/* The explanation says what passing means, so it shows only on a pass; the reason above
          says what happened otherwise, and "What is checked and how?" lists every check. */}
      {row.explain && row.status === 'passed' && <Text fontSize="13px" color="fg.muted">{row.explain}</Text>}
      {used && <Text textStyle="caption" color="fg.muted">Used by: {used}</Text>}
      {row.status === 'skipped' && <Text fontSize="13px" color="fg.muted">Not asked — {row.reason}.</Text>}
      {row.total !== null && row.cases.length > 0 && <>
        <Text {...SECTION}>Cases · {row.passed ?? 0} of {row.total} right</Text>
        {row.cases.map((c, i) => <Box key={i} display="flex" gap="6px" alignItems="flex-start">
          <Box aria-hidden color={c.ok ? 'success.solid' : c.ok === null ? 'warning.solid' : 'danger.solid'} pt="2px">
            {c.ok ? <Check size={14} /> : c.ok === null ? <Circle size={14} /> : <X size={14} />}</Box>
          <Box {...HIDDEN}>{c.ok ? 'passed' : c.ok === null ? 'could not tell' : 'failed'}</Box>
          <Text fontSize="13px">{c.note}</Text>
        </Box>)}
      </>}
      {summaryOnly && <Text textStyle="caption" color="fg.muted">
        Details are kept only for the test you just ran. Test again to see them.</Text>}
      {row.requests.map((r, i) => {
        const of = row.requests.length > 1 ? ` · request ${i + 1} of ${row.requests.length}` : ''
        const timing = [r.ms !== null && `Took ${secs(r.ms)}`, r.first_ms !== null && `first word ${secs(r.first_ms)}`]
          .filter(Boolean).join(' · ')
        return <Grid key={i} gap="6px">
          {r.label && <Text fontSize="12px" fontWeight={600} color="fg.muted">{r.label}</Text>}
          <Text {...SECTION}>What was sent{of}</Text><Box {...CODE}>{r.sent}</Box>
          <Text {...SECTION}>What came back{of}</Text><Box {...CODE}>{r.got}</Box>
          {timing && <Text textStyle="caption" color="fg.muted">{timing}</Text>}
        </Grid>
      })}
    </Grid>}
  </Box>
}
