import { Bar, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Box, Flex, chartSeries } from '@varic/ui'
import type { AgentUsageReport } from '../../../../services/agentsLocalTypes'
import { Panel } from './parts'
import { compact, cost, day } from './format'

const ink = (token: string) => `var(--chakra-colors-${token})`
const c = { muted: ink('fg-muted'), border: ink('border-default'), card: ink('bg-surface'), hover: ink('bg-hover'), text: ink('fg-default') }
const TOOLTIP = {
  contentStyle: { background: c.card, border: `1px solid ${c.border}`, borderRadius: '6px', fontSize: '12px' },
  labelStyle: { color: c.muted },
  itemStyle: { color: c.text },
}

type Daily = AgentUsageReport['daily']

/** One chart: a bar of cost per day, and the day's runs as a line over it. */
export function DailyChart({ daily }: { daily: Daily }) {
  const legend = <Flex gap="14px" fontSize="12px" color="fg.muted" aria-hidden>
    <Flex align="center" gap="6px"><Box w="10px" h="10px" bg={chartSeries[0]} opacity={0.35} />Cost</Flex>
    <Flex align="center" gap="6px"><Box w="14px" h="2px" bg={chartSeries[1]} />Runs</Flex></Flex>
  const label = `Daily cost and runs: ${daily.map(d => `${day(d.date)} ${cost(d.cost_usd)}, ${d.runs} runs`).join('; ')}`
  return <Panel title="Daily" aside={legend}>
    <Box role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height={140}>
        <ComposedChart data={daily} margin={{ top: 4, right: 0, bottom: 0, left: 0 }} barCategoryGap={4}>
          <XAxis dataKey="date" hide />
          <YAxis yAxisId="cost" hide />
          <YAxis yAxisId="runs" hide orientation="right" allowDecimals={false} />
          <Tooltip {...TOOLTIP} cursor={{ fill: c.hover }} labelFormatter={day}
            formatter={(v: number, name: string) => name === 'cost_usd' ? [cost(v), 'Cost'] : [compact(v), 'Runs']} />
          <Bar yAxisId="cost" dataKey="cost_usd" fill={chartSeries[0]} fillOpacity={0.35} isAnimationActive={false} />
          <Line yAxisId="runs" type="linear" dataKey="runs" stroke={chartSeries[1]} strokeWidth={1.5} dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </Box>
  </Panel>
}
