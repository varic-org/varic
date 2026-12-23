import type { ReactNode } from 'react'
import { Box, Flex, Text } from '../../../design-system'
import type { HarnessModel } from '../../../services/devtoolsService'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import type { NType, CanvasPalette } from './workflowCanvas'
import { TRIGGER_OPTIONS } from './workflowRunInputs'

// ─── inspector (per-node config) ──────────────────────────────────────────────
interface NodeStep { id: string; type: NType; ic?: string; label: string; sub?: string; cfg?: Record<string, string> }

const noteBox = (pal: CanvasPalette, children: ReactNode, green = false) => (
  <Box fontSize="12px" borderRadius="8px" p="9px 11px" bg={green ? pal.successBg : pal.chipBg} color={green ? pal.noteGreenText : pal.muted2} border={green ? `1px solid ${pal.successBorder}` : undefined}>{children}</Box>
)

// weight 600 is the sub-label step (a block nested inside a section), 700 the section's own.
const fieldLabel = (pal: CanvasPalette, t: string, mb = '6px', weight = 700) => (
  <Text fontSize="11px" letterSpacing="0.06em" textTransform="uppercase" color={pal.muted2} fontWeight={weight} mb={mb}>{t}</Text>
)

// One labelled block of the panel. Sections are SIBLINGS (the forms return fragments),
// so the hairline falls between blocks and `_last` drops it after the final one.
const sec = (pal: CanvasPalette) => ({ px: '18px', py: '16px', borderBottom: `1px solid ${pal.border}`, _last: { borderBottom: 'none' } })
type SecProps = ReturnType<typeof sec>

const sectionHead = (pal: CanvasPalette, label: string, meta?: ReactNode) => (
  <Flex align="baseline" justify="space-between" mb="6px">{fieldLabel(pal, label, '0')}{meta}</Flex>
)

// Plain help under a control. A filled noteBox is for STATE only (empty, live,
// destructive, failed); an explainer is text.
const help = (pal: CanvasPalette, children: ReactNode, mt = '8px') => (
  <Text fontSize="12px" lineHeight="1.5" color={pal.muted2} mt={mt}>{children}</Text>
)

const triggerKeyFor = (step: NodeStep) => step.cfg?.trigger ?? TRIGGER_OPTIONS.find(o => o.sub === step.sub)?.key ?? ''

// action nodes carry "Integration · capability" in their preset sub; cfg wins once applied
const SUB_INTG: Record<string, string> = { github: 'github', database: 'database' }

function parseActionMeta(step: NodeStep): [string, string] {
  if (step.cfg?.integration) return [step.cfg.integration, step.cfg.capability ?? '']
  const parts = (step.sub ?? '').split('·').map(s => s.trim())
  const first = (parts[0] ?? '').toLowerCase()
  return [SUB_INTG[first] ?? first, parts[1] ?? '']
}

const DOW = [['Mon', 'Monday'], ['Tue', 'Tuesday'], ['Wed', 'Wednesday'], ['Thu', 'Thursday'], ['Fri', 'Friday'], ['Sat', 'Saturday'], ['Sun', 'Sunday']] as const

const dowLabel = (d: string) => DOW.find(([k]) => k === d)?.[1] ?? d

const ordinal = (n: string) => { const i = parseInt(n, 10); const s = ['th', 'st', 'nd', 'rd'][(i % 100 - i % 10 === 10 ? 0 : i % 10)] || 'th'; return `${i}${s}` }

const FREQ_OPTIONS = [['5m', 'Every 5 minutes'], ['15m', 'Every 15 minutes'], ['30m', 'Every 30 minutes'], ['hourly', 'Every hour'], ['daily', 'Every day'], ['weekday', 'Every weekday (Mon–Fri)'], ['weekly', 'Every week'], ['monthly', 'Every month']] as const

const FREQ_HAS_TIME = ['daily', 'weekday', 'weekly', 'monthly']

function cronSummary(freq: string, time: string, dow: string, dom: string): { label: string; sub: string } {
  switch (freq) {
    case '5m': return { label: 'Every 5 minutes', sub: 'Schedule · 5 min' }
    case '15m': return { label: 'Every 15 minutes', sub: 'Schedule · 15 min' }
    case '30m': return { label: 'Every 30 minutes', sub: 'Schedule · 30 min' }
    case 'hourly': return { label: 'Every hour', sub: 'Schedule · hourly' }
    case 'weekday': return { label: `Every weekday at ${time}`, sub: 'Schedule · weekday' }
    case 'weekly': return { label: `Every ${dowLabel(dow)} at ${time}`, sub: 'Schedule · weekly' }
    case 'monthly': return { label: `Monthly on the ${ordinal(dom)} at ${time}`, sub: 'Schedule · monthly' }
    default: return { label: `Every day at ${time}`, sub: 'Schedule · daily' }
  }
}

// The agent node's model comes from the SHARED catalog (the same GET /harnesses/
// rows chat and the harness editor read) — not a hardcoded three-item list that
// drifts every time a model ships.
//
// BACKWARD COMPATIBILITY: workflows saved before this stored a tier ALIAS in
// cfg.model ('opus' | 'sonnet' | 'haiku' | 'fable'). Those values still run
// unchanged on both hosts; here they only need to LABEL correctly, which they do
// via each catalog row's `aliases`. New saves write the real catalog id.
// A TIER TOKEN names the project default's model at a tier — whatever vendor the project
// selected, or its own server — and the server resolves it at run time. It is never a
// catalog row, so it is kept exactly as stored and labelled from this list.
const TIER_PRESETS = [
  { value: 'tier:cheap', label: 'Project default · fast', detail: "The fast model of your project's AI provider. Follows the project's model setting." },
  { value: 'tier:mid', label: 'Project default · balanced', detail: "The balanced model of your project's AI provider. Follows the project's model setting." },
  { value: 'tier:best', label: 'Project default · most capable', detail: "The most capable model of your project's AI provider. Follows the project's model setting." },
]
const LAST_DITCH_MODEL = 'tier:cheap'

function resolveModelId(models: HarnessModel[], stored: string): string {
  if (!stored || stored.startsWith('tier:')) return stored
  if (models.some(m => m.id === stored)) return stored
  const aliased = models.find(m => m.aliases?.includes(stored))
  // An id we don't recognise SURVIVES unchanged. Quietly rewriting it to
  // something we do recognise is the silent-swap this whole change exists to stop.
  return aliased ? aliased.id : stored
}

function modelLabel(models: HarnessModel[], stored: string): string {
  const id = resolveModelId(models, stored)
  return TIER_PRESETS.find(t => t.value === id)?.label ?? models.find(m => m.id === id)?.name ?? modelIdLabel(stored)
}

function typeNote(pal: CanvasPalette, t: NType): ReactNode {
  const h = (c: ReactNode) => help(pal, c, '0')
  switch (t) {
    case 'read': return h('Reads one thing from a connected source. Its output feeds the next step.')
    case 'query': return h(<>Returns a <b>list</b> → connect a loop after it to act per row.</>)
    case 'action': return h('Does/mutates something. Reversible by default; mark destructive ones to force a gate.')
    case 'dest': return <Box fontSize="12px" borderRadius="8px" p="9px 11px" color={pal.errorText} bg={pal.dangerBg}>Destructive → put a 🧑‍⚖️ Human gate before it.</Box>
    case 'llm': return h('One-shot LLM step (classify / judge / summarize) — not a loop.')
    case 'gate': return noteBox(pal, <>Pauses for Approve/Reject. Approving <b>resumes from here</b> — nothing before re-runs.</>, true)
    case 'loop': return h(<>Iterates the <b>rows</b> from the previous step. Steps <b>inside the band</b> (use the ＋ on the edge to End-loop) run <b>once per row</b>; steps after <b>End-loop</b> run once.</>)
    case 'loop_end': return h(<>Closes the loop. Steps after this run <b>once</b>, with the loop's results as input. Delete this or the For-each to remove the whole loop.</>)
    case 'create_issue': return h(<>Creates a ticket in the workspace’s tracker — or, when a finding with the same <b>fingerprint</b> was filed before, comments the new evidence on that ticket. Never searches, never changes a status.</>)
    default: return null
  }
}

export { DOW, FREQ_HAS_TIME, FREQ_OPTIONS, LAST_DITCH_MODEL, SUB_INTG, TIER_PRESETS, cronSummary, dowLabel, fieldLabel, help, modelLabel, noteBox, ordinal, parseActionMeta, resolveModelId, sec, sectionHead, triggerKeyFor, typeNote }
export type { NodeStep, SecProps }
