import { Box, Flex, Text } from '@varic/ui'
import { colors } from '../design-system'
import type { Box as BoxRow, BoxStatus } from '@varic/shared'
import { statusVisual, heartbeatAgeSeconds, formatAge, type StatusKey } from './status'
import StatusBadge from './StatusBadge'
import { HeaderCell, cell } from './tableParts'

const COLS = ['', 'BOX', 'WORKSPACE', 'RUNS ON', 'STATE', 'SEEN', 'WORK', 'DISK', 'VERSION']

// Mirrors host_work.MIN_FREE_GB: below it the box refuses work.
const MIN_FREE_GB = 10

const STATUS_KEY: Record<BoxStatus, StatusKey> = {
  online: 'up',
  never_seen: 'waiting',
  offline: 'failed',
  disabled: 'stood_down',
}

/** The VERSION cell: muted on the server's release, warn on another patch or none named, risk on
 *  another minor or major. A box that never reported shows a dash. */
function version(b: BoxRow, server: string): { text: string; color: string; flagged: boolean; title?: string } {
  if (b.observed_at === null) return { text: '—', color: colors.muted, flagged: false }
  if (b.version_state === 'match') return { text: `v${b.agent_version}`, color: colors.muted, flagged: false, title: b.runner_version || undefined }
  const runs = server ? `server runs v${server}` : undefined
  if (b.version_state === 'unknown') return { text: 'unknown', color: colors.warn, flagged: true, title: runs }
  const incompatible = b.version_state === 'incompatible'
  return {
    text: `v${b.agent_version}`,
    color: incompatible ? colors.riskOff : colors.warn,
    flagged: true,
    title: runs && (incompatible ? `${runs} — may not work` : runs),
  }
}

function Row({ b, server, now }: { b: BoxRow; server: string; now: number }) {
  const key = STATUS_KEY[b.status]
  const v = statusVisual(key)
  // last_seen_at is the freshest stamp (the server takes the newer of its two), as everywhere.
  const seen = heartbeatAgeSeconds(b.last_seen_at, now)
  const lowDisk = b.observed_at !== null && b.disk_free_gb < MIN_FREE_GB
  const failed = key === 'failed'
  const ver = version(b, server)
  const verLabel = (b.observed_at === null ? '' : `, version ${ver.text}`) + (ver.flagged ? ', on another version than the server' : '')

  return (
    <Box
      as="tr"
      bg={colors.cardBg}
      _hover={{ bg: colors.rowHover }}
      aria-label={`${b.name} ${b.workspace_name} — ${b.status_label}, seen ${formatAge(seen)}${verLabel}`}
      borderLeft={failed ? '2px solid' : '2px solid transparent'}
      borderLeftColor={failed ? colors.riskOff : 'transparent'}
    >
      <Box as="td" {...cell} w="28px">
        <Text as="span" fontSize="10px" color={v.color}>{v.glyph}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="h2" fontSize="13px" fontWeight={600} color={colors.text}>
          {b.name}
        </Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="body" fontSize="12px" color={colors.muted}>{b.workspace_name || '—'}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="11px" color={b.runs_on === 'box' ? colors.text : colors.muted}>
          {b.runs_on || '—'}
        </Text>
      </Box>
      <Box as="td" {...cell}>
        <StatusBadge statusKey={key} label={b.status_label} />
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="12px" color={colors.muted}>{formatAge(seen)}</Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="11px" color={colors.muted}>
          {b.running}/{b.max_concurrent}
          {b.queued > 0 ? ` · ${b.queued} queued` : ''}
        </Text>
      </Box>
      <Box as="td" {...cell}>
        <Text
          textStyle="code"
          fontSize="11px"
          color={lowDisk ? colors.riskOff : colors.muted}
          fontWeight={lowDisk ? 600 : 400}
        >
          {b.observed_at ? `${b.disk_free_gb} GB` : '—'}
        </Text>
      </Box>
      <Box as="td" {...cell}>
        <Text textStyle="code" fontSize="11px" color={ver.color} fontWeight={ver.flagged ? 600 : 400} title={ver.title}>
          {ver.text}
        </Text>
      </Box>
    </Box>
  )
}

export default function BoxesTable({ rows, server, now }: { rows: BoxRow[]; server: string; now: number }) {
  if (rows.length === 0) {
    return (
      <Flex justify="center" py="24px">
        <Text textStyle="body" fontSize="13px" color={colors.muted}>No boxes connected.</Text>
      </Flex>
    )
  }
  return (
    <Box
      border="1px solid"
      borderColor={colors.border}
      borderRadius="8px"
      overflow="auto"
      maxH="50vh"
      mb="24px"
    >
      <Box as="table" w="100%" borderCollapse="collapse" role="table">
        <Box as="thead" position="sticky" top="0" bg={colors.headerBg} zIndex={1}>
          <Box as="tr">
            {COLS.map((c, i) => (
              <HeaderCell key={i} label={c} />
            ))}
          </Box>
        </Box>
        <Box as="tbody">
          {rows.map((b) => (
            <Row key={b.id} b={b} server={server} now={now} />
          ))}
        </Box>
      </Box>
    </Box>
  )
}
