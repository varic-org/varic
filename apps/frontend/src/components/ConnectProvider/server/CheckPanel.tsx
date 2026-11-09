// Test server's results, Variant D "Problems first" (30-design.md; Ashwani, 2026-10-18): the
// verdict, then Must fix, then Warnings, then "Show all N checks" grouped by tier, then
// "What is checked and how?". One component for both hosts; the host picks the columns.
import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Grid, Text } from '@varic/ui'
import { ChevronDown, ChevronRight, CircleAlert, CircleCheck, Info } from '@varic/ui/icons'
import type { CheckRow as Row, CheckTier } from '../../../services/endpointTypes'
import { CheckRow, PendingRow } from './CheckRow'
import type { EndpointChecks } from './useEndpointChecks'
import {
  CONNECTION, LONG_WAIT, NO_PROBLEMS, connectionFailure, currentLine, elapsed, intro, isActive, metaLine,
  provenance, sections, verdictOf,
} from './endpointChecks'
import type { VerdictTone } from './endpointChecks'
import { ProbeLine } from './serverParts'

const SECTION_HEAD = { fontSize: '12px', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: 'fg.default' } as const
const HIDDEN = { position: 'absolute', w: '1px', h: '1px', overflow: 'hidden', clip: 'rect(0 0 0 0)' } as const
const TIERS: { tier: CheckTier; head: string; caption: string }[] = [
  { tier: 'required', head: 'Required', caption: 'Must pass to save' },
  { tier: 'recommended', head: 'Recommended', caption: 'Warn only — you can still save' },
  { tier: 'optional', head: 'Optional', caption: 'For information' },
]
const TONE: Record<VerdictTone, { bg: string; border: string; title: string; Icon: typeof Info }> = {
  ok: { bg: 'success.subtle', border: 'success.solid', title: 'fg.default', Icon: CircleCheck },
  warn: { bg: 'warning.subtle', border: 'warning.solid', title: 'fg.default', Icon: CircleAlert },
  bad: { bg: 'danger.subtle', border: 'danger.solid', title: 'danger.solid', Icon: CircleAlert },
  neutral: { bg: 'bg.subtle', border: 'border.default', title: 'fg.default', Icon: Info },
}

interface CheckPanelProps {
  checks: EndpointChecks
  host: string
  columns: 1 | 2
  /** The model the form names now, when it is not the one these results are for. */
  staleFor?: string
}

function Section({ head, caption, children }: { head: string; caption: string; children: ReactNode }) {
  return <Box mt="14px">
    <Flex align="baseline" gap="8px" mb="4px"><Text {...SECTION_HEAD}>{head}</Text>
      <Text textStyle="caption" color="fg.muted">{caption}</Text></Flex>
    {children}
  </Box>
}

function Disclosure({ label, open, onToggle, children }: { label: string; open: boolean; onToggle: () => void; children: ReactNode }) {
  return <Box mt="12px">
    <Button variant="ghost" size="sm" h="auto" p="0" gap="4px" fontSize="13px" fontWeight="normal" color="fg.muted"
      aria-expanded={open} onClick={onToggle}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}{label}</Button>
    {open && <Box mt="6px">{children}</Box>}
  </Box>
}

export function CheckPanel({ checks, host, columns, staleFor }: CheckPanelProps) {
  const { run, catalog, total, error } = checks
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [showAll, setShowAll] = useState(false)
  const [explain, setExplain] = useState(false)
  const [now, setNow] = useState(Date.now())
  const running = isActive(run)
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [running])
  useEffect(() => { setOpen(new Set()); setShowAll(false) }, [run?.run_id])

  const toggle = (key: string) => setOpen(prev => {
    const next = new Set(prev)
    if (next.has(key)) next.delete(key); else next.add(key)
    return next
  })
  const jump = (id: string) => {
    setOpen(prev => new Set(prev).add(`block-${id}`))
    setTimeout(() => {
      const el = document.getElementById(`check-block-${id}`)
      el?.focus(); el?.scrollIntoView({ block: 'center' })
    }, 0)
  }

  const verdict = run ? verdictOf(run, total) : null
  // Progress every fifth check, and each required check that fails as it lands. The verdict
  // is NOT repeated here: its own box is a status/alert region and would be read twice.
  const announce = useMemo(() => {
    if (!run || verdict) return ''
    const last = run.rows[run.rows.length - 1]
    if (last && last.tier === 'required' && last.status === 'failed') return `${last.title} failed.`
    const done = run.rows.length
    return done % 5 === 0 ? `Checking ${Math.min(done + 1, total)} of ${total}.` : ''
  }, [run, verdict, total])

  if (error) return <ProbeLine message={{ tone: 'error', text: error }} />

  const explainer = <Disclosure label="What is checked and how?" open={explain} onToggle={() => setExplain(v => !v)}>
    <Grid gap="10px">{TIERS.map(t => <Box key={t.tier}>
      <Text {...SECTION_HEAD}>{t.head}</Text>
      {catalog.filter(c => c.tier === t.tier).map(c => <Text key={c.id} fontSize="13px" mt="4px">
        <Text as="span" fontWeight={500}>{c.title}.</Text> <Text as="span" color="fg.muted">{c.explain}</Text>
      </Text>)}
    </Box>)}</Grid>
  </Disclosure>

  if (!run) {
    return <Box mt="12px">
      <Text textStyle="caption" color="fg.muted">{intro(total)}</Text>
      {explainer}
    </Box>
  }

  const rowFor = (r: Row, section: string, reasonLine = true) => <CheckRow key={`${section}-${r.id}`} row={r}
    domId={`check-${section}-${r.id}`} open={open.has(`${section}-${r.id}`)} onToggle={() => toggle(`${section}-${r.id}`)}
    reasonLine={reasonLine} />
  const failure = connectionFailure(run)
  const { block, warn, passed } = sections(run)
  const seconds = checks.startedAt ? ((checks.endedAt ?? now) - checks.startedAt) / 1000 : null
  const byId = new Map(run.rows.map(r => [r.id, r]))
  const current = catalog.find(c => !byId.has(c.id))
  const stack = (items: ReactNode[]) => {
    if (columns === 1) return <Box>{items}</Box>
    const half = Math.ceil(items.length / 2)
    return <Grid templateColumns={{ base: '1fr', md: '1fr 1fr' }} columnGap="24px">
      <Box>{items.slice(0, half)}</Box><Box>{items.slice(half)}</Box></Grid>
  }
  const tone = verdict ? TONE[verdict.tone] : null

  return <Box mt="12px" position="relative">
    <Box aria-live="polite" {...HIDDEN}>{announce}</Box>
    {staleFor && <Box mb="10px" p="8px 12px" border="1px dashed" borderColor="border.default" borderRadius="6px">
      <Text fontSize="13px">These results are for {run.tested_model || run.requested_model}.</Text></Box>}
    <Box opacity={staleFor ? 0.5 : 1}>
      {running && <Box>
        <Box role="progressbar" aria-label="Test progress" aria-valuemin={0} aria-valuemax={total}
          aria-valuenow={run.rows.length} aria-valuetext={`${run.rows.length} of ${total} checks done`}
          h="6px" borderRadius="3px" bg="bg.hover" overflow="hidden">
          <Box h="100%" bg="accent.solid" w={`${(100 * run.rows.length) / total}%`} transition="width 0.3s"
            css={{ '@media (prefers-reduced-motion: reduce)': { transition: 'none' } }} />
        </Box>
        <Flex justify="space-between" mt="6px" fontSize="13px">
          <Text fontSize="13px">{currentLine(run, current?.title)}</Text>
          <Text fontSize="13px" color="fg.muted" fontVariantNumeric="tabular-nums">{elapsed(seconds ?? 0)}</Text>
        </Flex>
        <Text textStyle="caption" color="fg.muted" mt="4px">{LONG_WAIT}</Text>
      </Box>}

      {verdict && tone && <Box id="check-verdict" tabIndex={-1} role={verdict.tone === 'bad' ? 'alert' : 'status'}
        mt="4px" p="12px 14px" borderRadius="6px" bg={tone.bg} border="1px solid" borderColor={tone.border}
        display="grid" gridTemplateColumns="20px 1fr" gap="10px">
        <Box color={tone.border} pt="2px"><tone.Icon size={20} /></Box>
        <Box>
          <Text textStyle="h2" color={tone.title}>{verdict.title}</Text>
          <Text textStyle="bodySmall" lineHeight="1.5" mt="2px">
            {verdict.names.length ? (() => {
              // The body with each failing check's name as a jump link to its row.
              const listed = verdict.names.map(n => n.title).join(', ')
              const at = verdict.body.indexOf(listed)
              return <>
                {verdict.body.slice(0, at)}
                {verdict.names.map((n, i) => <Text as="span" key={n.id}>{i ? ', ' : ''}
                  <Button variant="link" size="sm" h="auto" p="0" minW="0" color="inherit" textDecoration="underline"
                    verticalAlign="baseline" onClick={() => jump(n.id)}>{n.title}</Button></Text>)}
                {verdict.body.slice(at + listed.length)}
              </>
            })() : verdict.body}
          </Text>
        </Box>
      </Box>}

      {metaLine(run, host, seconds) && <Text textStyle="caption" color="fg.muted" mt="8px">{metaLine(run, host, seconds)}</Text>}

      {failure ? <Box mt="10px">
        {rowFor(failure, 'block', false)}
        <Text textStyle="caption" color="fg.muted" mt="8px">
          The other {total - run.rows.filter(r => CONNECTION.includes(r.id) && r.status === 'passed').length - 1} checks need a working connection, so they didn&apos;t run.
        </Text>
      </Box> : <>
        {block.length > 0 && <Section head={`Must fix · ${block.length}`} caption="Blocks saving">{block.map(r => rowFor(r, 'block'))}</Section>}
        {warn.length > 0 && run.verdict !== 'stopped' && <Section head={`Warnings · ${warn.length}`} caption="You can still save">
          {warn.map(r => rowFor(r, 'warn'))}</Section>}
        {running && !block.length && !warn.length && <Text textStyle="bodySmall" color="fg.muted" mt="12px">{NO_PROBLEMS}</Text>}
        <Disclosure open={showAll} onToggle={() => setShowAll(v => !v)}
          label={`Show all ${total} checks · ${running ? `${run.rows.length} done` : run.verdict === 'stopped' ? `${run.rows.filter(r => r.reason !== 'Stopped').length} ran` : `${passed} passed`}`}>
          {TIERS.map(t => {
            const items = catalog.filter(c => c.tier === t.tier).map(c => {
              const r = byId.get(c.id)
              return r ? rowFor(r, 'all') : <PendingRow key={c.id} title={c.title} running={running && c.id === current?.id} />
            })
            return <Section key={t.tier} head={t.head} caption={t.caption}>{stack(items)}</Section>
          })}
        </Disclosure>
      </>}

      {explainer}
      {!running && run.requests > 0 && <Text textStyle="caption" color="fg.muted" mt="12px">{provenance(run)}</Text>}
    </Box>
  </Box>
}
