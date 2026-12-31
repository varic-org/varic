// The last 7 days at a glance: runs, success, typical duration, cost, when it runs next, and a bar
// per day (green finished, red failed).
import { Box, Flex, HelpPopover, Text } from '@varic/ui'
import type { AgentUsageReport, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { cost, duration } from '../UsageView/format'
import { stamp } from '../triggerPresentation'
import { proactiveLabel } from '../proactiveSchedule'


export function nextRun(agent: Pick<LocalAgent, 'proactive' | 'proactive_tz'>, triggers: AgentTrigger[]): string {
  const on = triggers.filter(t => t.enabled)
  const next = on.map(t => t.next_fire_at).filter((t): t is string => !!t).sort()[0]
  if (next) return stamp(next)
  if (on.length) return 'On its next event'
  if (agent.proactive) return proactiveLabel(agent.proactive, agent.proactive_tz)
  return triggers.length ? 'Paused' : 'When messaged'
}

function Stat({ label, value, tone, tip }: { label: string; value: string; tone?: string; tip?: string }) {
  return <Flex direction="column" gap="2px" minW="0">
    <Text fontSize="20px" fontWeight={600} letterSpacing="-0.01em" fontVariantNumeric="tabular-nums" whiteSpace="nowrap" color={tone}>{value}</Text>
    <Flex align="center" gap="4px" minW="0"><Text fontSize="12px" color="fg.muted" truncate>{label}</Text>
      {tip && <HelpPopover label={label}><Text fontSize="12.5px" lineHeight="1.5">{tip}</Text></HelpPopover>}</Flex>
  </Flex>
}

const dayName = (date: string) => new Date(`${date}T00:00:00`).toLocaleDateString([], { weekday: 'short' })
/** The bars in words, for a screen reader. */
export const barsLabel = (days: AgentUsageReport['daily']) =>
  `Last 7 days: ${days.map(d => `${dayName(d.date)} ${d.runs} run${d.runs === 1 ? '' : 's'}${d.failed ? `, ${d.failed} failed` : ''}`).join('; ')}`
// Failed is hatched as well as red, so it reads without colour.
const HATCH = 'repeating-linear-gradient(135deg, transparent 0 2px, var(--chakra-colors-bg-canvas) 2px 3px)'

/** A bar per day: finished on the bottom in green, failed on top in red and hatched, scaled to the busiest day. */
export function DayBars({ days, h = 32, w = 10 }: { days: AgentUsageReport['daily']; h?: number; w?: number }) {
  const most = Math.max(1, ...days.map(d => d.runs))
  const tall = (n: number) => `${Math.max(2, Math.round(n / most * h))}px`
  return <Flex align="flex-end" gap={`${Math.max(2, w / 2.5)}px`} h={`${h}px`} role="img" aria-label={barsLabel(days)}>
    {days.map(d => <Flex key={d.date} direction="column" justify="flex-end" gap="1px" w={`${w}px`} h="100%">
      {d.failed > 0 && <Box h={tall(d.failed)} bg="danger.solid" bgImage={HATCH} borderRadius="1px" />}
      <Box h={d.runs - d.failed ? tall(d.runs - d.failed) : '2px'} bg={d.runs - d.failed ? 'success.solid' : 'border.default'} borderRadius="1px" />
    </Flex>)}
  </Flex>
}

interface HealthStripProps { agent: LocalAgent; usage: AgentUsageReport | null; triggers: AgentTrigger[] }

export function HealthStrip({ agent, usage, triggers }: HealthStripProps) {
  const t = usage?.totals
  const ok = t ? t.runs - t.failed : 0
  const pct = t?.runs ? Math.round(ok / t.runs * 100) : null
  const days = usage?.daily ?? []
  const tip = t ? `Last 7 days: ${t.runs} runs, ${t.failed} failed` : ''
  return <Flex as="section" aria-label="Last 7 days" align="flex-end" columnGap="32px" rowGap="14px" wrap="wrap" pb="18px"
    borderBottomWidth="1px" borderColor="border.subtle">
    <Stat label="Runs · 7 days" value={t ? String(t.runs) : '—'} />
    <Stat label="Success" value={pct === null ? '—' : `${pct}%`} tone={pct !== null && pct < 80 ? 'danger.solid' : undefined} />
    <Stat label="Avg duration" value={duration(usage?.per_run.duration_ms ?? null)} />
    <Stat label={t?.unpriced_runs ? `Cost · ${t.unpriced_runs} unpriced` : 'Cost · 7 days'}
      value={t && (t.cost_usd || !t.unpriced_runs) ? cost(t.cost_usd) : '—'}
      tip={t?.unpriced_runs ? 'Runs whose model has no known price are not counted.' : undefined} />
    <Stat label="Next run" value={nextRun(agent, triggers)} />
    <Flex ml="auto" direction="column" align="flex-end" gap="4px" title={tip || undefined}>
      <DayBars days={days} />
      <Flex gap="4px" aria-hidden>{days.map(d => <Text key={d.date} w="10px" textAlign="center" fontSize="10px" color="fg.subtle">
        {new Date(`${d.date}T00:00:00`).toLocaleDateString([], { weekday: 'narrow' })}</Text>)}</Flex>
    </Flex>
  </Flex>
}
