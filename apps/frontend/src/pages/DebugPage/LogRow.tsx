import { memo } from 'react'
import { Flex, Text, Code } from '@varic/ui'
import { runnerLabel } from './StatusStrip'

// Cycle of *.solid hues used to color-code runner tags by id hash. accent is
// reserved for the backend, info for the llm transparency log; system uses
// fg.muted. These are semantic scale tokens (no raw hex). Picked for contrast on
// the dark terminal surface.
const RUNNER_HUES = [
  'success.solid',
  'warning.solid',
  'type.frontend.solid',
  'type.backend.solid',
  'type.fullstack.solid',
]

function hueForSource(source: string): string {
  if (source === 'backend') return 'accent.solid'
  if (source === 'llm') return 'info.solid'
  if (source === 'system') return 'fg.muted'
  // runner:<id> — hash the id portion to a stable hue.
  let h = 0
  for (let i = 0; i < source.length; i++) h = (h * 31 + source.charCodeAt(i)) >>> 0
  return RUNNER_HUES[h % RUNNER_HUES.length]
}

function fmtTime(ts?: number): string {
  if (ts == null) return '--:--:--.---'
  const d = new Date(ts)
  const p = (n: number, w = 2) => String(n).padStart(w, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`
}

export interface RenderEntry {
  seq: number // monotonic, assigned when the entry enters the buffer (stable React key)
  source: string
  stream: string
  line: string
  ts?: number
}

export type LogLevel = 'error' | 'warning' | 'normal'

// FB-11: color by PARSED level, not stream. Python logging routes INFO/DEBUG to
// stderr too — a leading level token wins over the stream; only token-less lines
// fall back to the old stream rule (stderr ⇒ error treatment). Uppercase tokens
// only, so prose like "Warning:" in app output doesn't false-positive. The token may follow
// a logger's prefix: `[date]` groups (backend, gunicorn's `[date] [pid] [INFO]`) or a bare
// `date time,ms` (host agent) — never a word of the message itself.
const LEVEL_RE =
  /^\s*(?:\[[^\]]*\]\s*)*(?:\d{4}-\d{2}-\d{2}[ T][\d:.,]+\s+)?\[?(INFO|DEBUG|WARNING|WARN|ERROR|CRITICAL)\]?(?!\w)/

export function levelForLine(line: string, stream: string): LogLevel {
  const m = LEVEL_RE.exec(line)
  if (m) {
    if (m[1] === 'ERROR' || m[1] === 'CRITICAL') return 'error'
    if (m[1] === 'WARNING' || m[1] === 'WARN') return 'warning'
    return 'normal' // INFO/DEBUG — normal fg even on stderr
  }
  return stream === 'stderr' ? 'error' : 'normal'
}

// llm two-tier rendering: '  │ ' body continuation lines are dimmed; headers normal.
const LLM_BODY_PREFIX = '  │ '

export function isDimmedBodyLine(line: string): boolean {
  return line.startsWith(LLM_BODY_PREFIX)
}

// One terminal line. Error level is NOT color-only: it gets a danger left border,
// a leading '!' marker, AND danger-colored text. Other levels keep a transparent
// 2px border so rows don't shift horizontally relative to error rows.
export const LogRow = memo(function LogRow({ entry, fg, names }: { entry: RenderEntry; fg: string; names?: Record<string, string> }) {
  const dimmed = isDimmedBodyLine(entry.line)
  const level = dimmed ? 'normal' : levelForLine(entry.line, entry.stream)
  const isErr = level === 'error'
  const color = dimmed ? 'gray.500' : isErr ? 'danger.solid' : level === 'warning' ? 'warning.solid' : fg
  return (
    <Flex
      align="flex-start"
      gap="10px"
      borderLeft="2px solid"
      borderColor={isErr ? 'danger.solid' : 'transparent'}
      pl={isErr ? '6px' : '8px'}
    >
      <Text as="span" w="92px" flexShrink={0} textAlign="right" color="gray.500" css={{ fontVariantNumeric: 'tabular-nums' }}>
        {fmtTime(entry.ts)}
      </Text>
      <Text as="span" w="110px" flexShrink={0} color={hueForSource(entry.source)} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={entry.source}>
        {runnerLabel(entry.source, names)}
      </Text>
      <Code flex="1" minW="0" bg="transparent" color={color} whiteSpace="pre-wrap" css={{ wordBreak: 'break-word' }}>
        {isErr ? '! ' : ''}{entry.line}
      </Code>
    </Flex>
  )
})
