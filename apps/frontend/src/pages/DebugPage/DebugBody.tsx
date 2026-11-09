import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import { Box, Flex, Text, Button, Input, SearchSelect, Badge } from '@varic/ui'
import { Filter } from '@varic/ui/icons'
import { LogRow, levelForLine, isDimmedBodyLine, type RenderEntry } from './LogRow'
import { StatusStrip, chipsFromSnapshot, exitSuffix, runnerLabel } from './StatusStrip'
import { devtoolsService } from '../../services'
import { feedbackService } from '../../services/feedbackService'

// Terminal surface stays dark in BOTH color modes (terminal convention). Scale
// tokens only — never raw hex, never a new design-system token.
const TERM_BG = 'gray.950'
const TERM_FG = 'gray.100'

const MEM_CAP = 5000 // entries kept in memory
const RENDER_CAP = 1000 // entries actually rendered
const PIN_THRESHOLD = 40 // px from bottom counted as "pinned"

// Monotonic id stamped onto every entry as it enters the buffer. Gives a STABLE
// React key (survives the sliding window) and lets the "N new" pill count real
// arrivals instead of reacting to filter/search/clear churn.
let _seq = 0

function normalize(e: LogEntry): RenderEntry {
  return {
    seq: _seq++,
    source: e.source || 'system',
    stream: e.stream === 'stderr' ? 'stderr' : 'stdout',
    line: e.line,
    ts: e.ts,
  }
}

interface DebugBodyProps {
  // Lifted so the drawer title bar can render the debug-mode checkbox.
  onDebugConfig(enabled: boolean): void
  searchRef: React.RefObject<HTMLInputElement>
}

// The Debug data engine + log surface. Mounts the live subscription and renders
// status strip + controls + terminal + footer. Mounted whenever the drawer is
// OPEN (even collapsed) so the tail keeps buffering; torn down only on close.
export default function DebugBody({ onDebugConfig, searchRef }: DebugBodyProps) {
  const bridge = typeof window !== 'undefined' ? window.varic : undefined

  const [entries, setEntries] = useState<RenderEntry[]>([])
  const [snapshot, setSnapshot] = useState<StatusSnapshot | null>(null)
  // projectId -> name, so runners read "runner · <name>" instead of "runner:<id>".
  const [projectNames, setProjectNames] = useState<Record<string, string>>({})

  // Controls.
  const [sourceFilter, setSourceFilter] = useState('all')
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [errorsOnly, setErrorsOnly] = useState(false)
  const [paused, setPaused] = useState(false)
  const [copied, setCopied] = useState(false)
  // "Send logs": pull the gzipped bundle over IPC and ride it on a minimal feedback POST.
  const [logSend, setLogSend] = useState<'idle' | 'sending' | 'sent' | 'partial' | 'failed' | 'offline'>('idle')
  const [logRef, setLogRef] = useState<number | null>(null)

  // Auto-scroll.
  const termRef = useRef<HTMLDivElement>(null)
  const [pinned, setPinned] = useState(true)
  const pinnedRef = useRef(pinned)
  pinnedRef.current = pinned
  const [newCount, setNewCount] = useState(0)

  // Pause buffers incoming entries; flush on resume.
  const pausedRef = useRef(paused)
  pausedRef.current = paused
  const bufferRef = useRef<RenderEntry[]>([])

  const pushEntries = useCallback((incoming: RenderEntry[]) => {
    setEntries((prev) => {
      const next = prev.concat(incoming)
      return next.length > MEM_CAP ? next.slice(next.length - MEM_CAP) : next
    })
  }, [])

  // Backfill + subscribe on mount; unsubscribe on unmount.
  useEffect(() => {
    if (!bridge) return
    let active = true

    bridge.recentLogs?.().then((logs) => {
      if (active && Array.isArray(logs)) setEntries(logs.map(normalize).slice(-MEM_CAP))
    }).catch(() => {})
    bridge.status?.().then((s) => { if (active) setSnapshot(s) }).catch(() => {})
    bridge.getConfig?.().then((c) => { if (active) onDebugConfig(!!c?.debug) }).catch(() => {})

    const unsubLog = bridge.onLog?.((e) => {
      const r = normalize(e)
      if (pausedRef.current) { bufferRef.current.push(r); return }
      pushEntries([r])
    })
    const unsubStatus = bridge.onStatus?.((s) => { setSnapshot(s) })

    return () => {
      active = false
      unsubLog?.()
      unsubStatus?.()
    }
  }, [bridge, pushEntries, onDebugConfig])

  // Resolve runner project names once (the strip + filter + log tags show "runner · <name>").
  useEffect(() => {
    let active = true
    devtoolsService.listProjects()
      .then((ps) => { if (active) setProjectNames(Object.fromEntries(ps.map((p) => [String(p.id), p.name]))) })
      .catch(() => {})
    return () => { active = false }
  }, [])

  // Debounce the search box (~120ms).
  useEffect(() => {
    const t = setTimeout(() => setSearch(searchInput), 120)
    return () => clearTimeout(t)
  }, [searchInput])

  // Flush the pause buffer on resume.
  useEffect(() => {
    if (!paused && bufferRef.current.length) {
      const buffered = bufferRef.current
      bufferRef.current = []
      pushEntries(buffered)
    }
  }, [paused, pushEntries])

  // Source options = backend + runners from the snapshot ∪ sources actually seen.
  const sourceOptions = useMemo(() => {
    const set = new Set<string>(['backend'])
    for (const id of Object.keys(snapshot?.runners ?? {})) set.add(`runner:${id}`)
    for (const e of entries) set.add(e.source)
    return Array.from(set)
  }, [snapshot, entries])

  const filtered = useMemo(() => {
    const q = search.toLowerCase()
    return entries.filter((e) => {
      if (sourceFilter !== 'all' && e.source !== sourceFilter) return false
      // FB-11: errors-only keys off the PARSED level (a leading INFO/DEBUG token on
      // stderr is not an error; a leading ERROR on stdout is). Dimmed llm body lines
      // never count.
      if (errorsOnly && (isDimmedBodyLine(e.line) || levelForLine(e.line, e.stream) !== 'error')) return false
      if (q && !e.line.toLowerCase().includes(q)) return false
      return true
    })
  }, [entries, sourceFilter, errorsOnly, search])

  const rendered = filtered.length > RENDER_CAP ? filtered.slice(filtered.length - RENDER_CAP) : filtered

  // Auto-scroll + "N new" pill. Keyed on the underlying buffer (entries), not on
  // `rendered.length`, so filter/search/errors-only/Clear changes never bump the
  // counter. We track the highest seq already accounted for and only count entries
  // that genuinely ARRIVED (seq beyond the baseline). Read `pinned` via a ref so
  // this fires on content changes, not on scroll-state flips.
  const lastSeqRef = useRef(-1)
  useEffect(() => {
    const el = termRef.current
    const maxSeq = entries.length ? entries[entries.length - 1].seq : -1
    // Clear (or any non-increase, e.g. window slide with no new tail) resets the
    // baseline without counting.
    const arrived = entries.filter((e) => e.seq > lastSeqRef.current).length
    lastSeqRef.current = maxSeq
    if (!el) return
    if (pinnedRef.current) {
      el.scrollTop = el.scrollHeight
      setNewCount(0)
    } else if (arrived > 0) {
      setNewCount((n) => n + arrived)
    }
  }, [entries])

  // Keep a pinned view glued to the bottom when the rendered set changes for a
  // NON-arrival reason (filter/search toggles). Scroll only — never touches the
  // counter (that's the arrival effect above).
  useEffect(() => {
    const el = termRef.current
    if (el && pinnedRef.current) el.scrollTop = el.scrollHeight
  }, [rendered.length])

  const onScroll = useCallback(() => {
    const el = termRef.current
    if (!el) return
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < PIN_THRESHOLD
    setPinned(atBottom)
    if (atBottom) setNewCount(0)
  }, [])

  const jumpToLatest = useCallback(() => {
    const el = termRef.current
    if (el) el.scrollTop = el.scrollHeight
    setPinned(true)
    setNewCount(0)
  }, [])

  // Copy ALL filtered lines (not just the rendered 1000) — honors "Copy all".
  const handleCopy = useCallback(() => {
    const text = filtered
      .map((e) => `${e.ts != null ? new Date(e.ts).toISOString() : '-'}  ${e.source}  ${e.line}`)
      .join('\n')
    navigator.clipboard?.writeText(text).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }).catch(() => {})
  }, [filtered])

  // Send the on-disk logs to the maintainers as a minimal feedback report (atomic POST).
  const sendLogs = useCallback(async () => {
    if (!bridge || logSend === 'sending') return
    if (!navigator.onLine) { setLogSend('offline'); return }
    setLogSend('sending')
    setLogRef(null)
    let logs: string | undefined
    let bundleFailed = false
    try {
      const b = await bridge.getLogBundle?.()
      if (b?.ok && b.data) logs = b.data
      else bundleFailed = true
    } catch { bundleFailed = true }
    try {
      const { id } = await feedbackService.submit({
        type: 'issue', body: 'Logs sent from Debug drawer', source: 'desktop', page: '/debug', logs,
      })
      setLogRef(id)
      // A "Send logs" button must NOT claim success when zero logs were attached.
      const next = bundleFailed ? 'partial' : 'sent'
      setLogSend(next)
      window.setTimeout(() => setLogSend((s) => (s === next ? 'idle' : s)), 8000)
    } catch {
      setLogSend('failed')
    }
  }, [bridge, logSend])

  const chips = chipsFromSnapshot(snapshot, projectNames)
  const allStopped =
    !!snapshot &&
    snapshot.orchestrator?.status !== 'up' &&
    Object.values(snapshot.runners ?? {}).every((r) => r.status !== 'up')

  const footer = chips.length
    ? chips.map((c) => `${c.label}: ${c.status}${exitSuffix(c.exitCode)}`).join('  ·  ')
    : 'No services running'

  return (
    <>
      {/* Status strip */}
      <Box flexShrink={0}>
        <StatusStrip chips={chips} />
      </Box>

      {/* Controls band */}
      <Flex
        px="20px" py="8px" gap="10px" align="center" wrap="wrap" flexShrink={0}
        bg="bg.surface" borderBottom="1px solid" borderColor="border.default"
      >
        {/* A filterable select, not a native one: the source list is one row per runner /
            backend / project and grows with the fleet — by the time it is long enough to
            need scrolling, scanning it is the slow part. */}
        <Box w="190px">
          <SearchSelect
            size="sm"
            items={[
              { value: 'all', label: 'All sources' },
              ...sourceOptions.map((s) => ({ value: s, label: runnerLabel(s, projectNames) })),
            ]}
            value={sourceFilter}
            onValueChange={(v) => setSourceFilter(v || 'all')}
            icon={<Filter size={13} />}
            placeholder="Filter by source"
            emptyText="No source matches that."
            aria-label="Filter by source"
          />
        </Box>
        <Input
          ref={searchRef}
          size="sm" w="220px" placeholder="Search…" value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          onKeyDown={(e) => {
            // Esc clears the search first (and is swallowed so it doesn't bubble
            // up to the drawer's collapse/close Esc handler).
            if (e.key === 'Escape' && searchInput) {
              e.stopPropagation()
              setSearchInput('')
            }
          }}
          aria-label="Search logs"
        />
        <Button
          variant="outline" size="sm"
          onClick={() => setErrorsOnly((v) => !v)}
          aria-pressed={errorsOnly}
          bg={errorsOnly ? 'danger.subtle' : undefined}
          color={errorsOnly ? 'danger.solid' : undefined}
          borderColor={errorsOnly ? 'danger.solid' : undefined}
          title="Show only error-level lines"
        >
          ⚠ Errors only
        </Button>
        <Button variant="outline" size="sm" onClick={() => setPaused((v) => !v)} title={paused ? 'Resume' : 'Pause'}>
          {paused ? 'Resume' : 'Pause'}
        </Button>
        {paused && <Badge tone="warning">Paused</Badge>}
        <Button variant="outline" size="sm" onClick={handleCopy} title="Copy filtered lines">
          {copied ? 'Copied ✓' : 'Copy all'}
        </Button>
        <Button
          variant="outline" size="sm" onClick={sendLogs} disabled={!bridge || logSend === 'sending'}
          title="Send the app logs to the maintainer with a feedback report"
        >
          {logSend === 'sending' ? 'Sending…' : 'Send logs'}
        </Button>
        {logSend === 'sent' && (
          <Box role="status" aria-live="polite"><Badge tone="success">Sent · ref #{logRef}</Badge></Box>
        )}
        {logSend === 'partial' && (
          <Box role="status" aria-live="assertive"><Badge tone="danger">Report sent — logs failed · ref #{logRef}</Badge></Box>
        )}
        {logSend === 'failed' && (
          <Box role="status" aria-live="assertive"><Badge tone="danger">Couldn&apos;t send — retry</Badge></Box>
        )}
        {logSend === 'offline' && (
          <Box role="status" aria-live="assertive"><Badge tone="warning">Offline — not sent</Badge></Box>
        )}
        <Button variant="outline" size="sm" onClick={() => bridge?.revealLogFile?.()} title="Reveal the log file in Finder">
          Reveal log file
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setEntries([])} title="Clears the view, not the log file.">
          Clear
        </Button>
      </Flex>

      {/* Terminal area */}
      <Box position="relative" flex="1" minH="0">
        <Box
          ref={termRef}
          as="pre"
          role="log"
          aria-live="polite"
          aria-label="Service logs"
          onScroll={onScroll}
          h="100%"
          overflowY="auto"
          bg={TERM_BG}
          color={TERM_FG}
          fontFamily="mono"
          fontSize="12px"
          lineHeight="1.5"
          p="10px 12px"
          m="0"
        >
          {rendered.length === 0 ? (
            <Flex h="100%" align="center" justify="center" direction="column" gap="10px">
              <Text color="gray.500" fontFamily="mono">
                {allStopped ? 'Services stopped — no logs.' : 'No log output yet.'}
              </Text>
              {allStopped && (
                <Button variant="solid" size="sm" onClick={() => bridge?.start?.()} title="Start services">
                  Start services
                </Button>
              )}
            </Flex>
          ) : (
            rendered.map((e) => <LogRow key={e.seq} entry={e} fg={TERM_FG} names={projectNames} />)
          )}
        </Box>
        {!pinned && newCount > 0 && (
          <Button
            variant="solid" size="sm"
            position="absolute" bottom="12px" left="50%" transform="translateX(-50%)"
            onClick={jumpToLatest}
            title="Scroll to the newest line"
          >
            ↓ Jump to latest · {newCount} new
          </Button>
        )}
      </Box>

      {/* Footer roll-up */}
      <Flex px="20px" py="6px" bg="bg.surface" borderTop="1px solid" borderColor="border.default" flexShrink={0}>
        <Text textStyle="caption" color="fg.muted" css={{ fontVariantNumeric: 'tabular-nums' }}>{footer}</Text>
      </Flex>
    </>
  )
}
