import { Box, Flex, Text } from '@varic/ui'
import { colors } from '../design-system'
import type { HostWorkRow, HostWorkState } from '@varic/shared'
import { statusVisual, heartbeatAgeSeconds, formatAge, type StatusKey } from './status'
import StatusBadge from './StatusBadge'
import { HeaderCell, cell } from './tableParts'

const COLS = ['', 'KIND', 'PROJECT', 'WORKSPACE', 'BOX', 'STATE', 'SINCE', 'TRY', 'NOTE']

const STATE: Record<HostWorkState, { key: StatusKey; label: string }> = {
  running: { key: 'up', label: 'Running' },
  queued: { key: 'waiting', label: 'Queued' },
  failed: { key: 'failed', label: 'Failed' },
  done: { key: 'stood_down', label: 'Done' },
}

function Row({ w, now }: { w: HostWorkRow; now: number }) {
  const s = STATE[w.state]
  const v = statusVisual(s.key)
  const since = heartbeatAgeSeconds(w.state === 'queued' ? w.created_at : w.claimed_at, now)
  const note = w.cancel_requested ? 'stop requested' : w.reason || w.phase

  return (
    <Box
      as="tr"
      bg={colors.cardBg}
      _hover={{ bg: colors.rowHover }}
      aria-label={`${w.kind} for ${w.project_name} — ${s.label}`}
    >
      <Box as="td" {...cell} w="28px">
        <Text as="span" fontSize="10px" color={v.color}>{v.glyph}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="11px" color={colors.text}>{w.kind}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="h2" fontSize="13px" fontWeight={600} color={colors.text}>
          {w.project_name}
        </Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="body" fontSize="12px" color={colors.muted}>{w.workspace_name || '—'}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="body" fontSize="12px" color={colors.muted}>{w.box || '—'}</Text>
      </Box>
      <Box as="td" {...cell}>
        <StatusBadge statusKey={s.key} label={s.label} />
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="12px" color={colors.muted}>{formatAge(since)}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="11px" color={w.attempt > 1 ? colors.warn : colors.muted}>
          {w.attempt}
        </Text>
      </Box>
      <Box as="td" {...cell} maxW="320px">
        <Text
          textStyle="body"
          fontSize="12px"
          color={colors.muted}
          title={note || undefined}
          overflow="hidden"
          textOverflow="ellipsis"
          whiteSpace="nowrap"
        >
          {note || '—'}
        </Text>
      </Box>
    </Box>
  )
}

export default function HostWorkQueue({ rows, now }: { rows: HostWorkRow[]; now: number }) {
  if (rows.length === 0) {
    return (
      <Flex justify="center" py="24px">
        <Text textStyle="body" fontSize="13px" color={colors.muted}>No box work queued or running.</Text>
      </Flex>
    )
  }
  return (
    <Box border="1px solid" borderColor={colors.border} borderRadius="8px" overflow="auto" maxH="50vh">
      <Box as="table" w="100%" borderCollapse="collapse" role="table">
        <Box as="thead" position="sticky" top="0" bg={colors.headerBg} zIndex={1}>
          <Box as="tr">
            {COLS.map((c, i) => (
              <HeaderCell key={i} label={c} />
            ))}
          </Box>
        </Box>
        <Box as="tbody">
          {rows.map((w) => (
            <Row key={w.id} w={w} now={now} />
          ))}
        </Box>
      </Box>
    </Box>
  )
}
