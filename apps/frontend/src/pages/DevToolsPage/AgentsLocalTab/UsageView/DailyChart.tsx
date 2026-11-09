import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Box, Text, chartSeries } from '@varic/ui'
import type { AgentUsageReport } from '../../../../services/agentsLocalTypes'
import { Panel } from './parts'
import { compact, cost, day } from './format'

const ink = (token: string) => `var(--chakra-colors-${token})`
const c = { muted: ink('fg-muted'), border: ink('border-default'), grid: ink('border-subtle'), card: ink('bg-surface'), hover: ink('bg-hover'), text: ink('fg-default') }
const MARGIN = { top: 8, right: 4, bottom: 0, left: 0 }
const AXIS = { tick: { fill: c.muted }, tickLine: false } as const
const TOOLTIP = {
  contentStyle: { background: c.card, border: `1px solid ${c.border}`, borderRadius: '6px', fontSize: '12px' },
  labelStyle: { color: c.muted },
  itemStyle: { color: c.text },
}

const TICKS = { '& .recharts-cartesian-axis-tick-value': { fontSize: '11px' } }

type Daily = AgentUsageReport['daily']

export function DailyChart({ daily }: { daily: Daily }) {
  const frame = (fmt: (v: number) => string, name: string, allowDecimals = true) => [
    <CartesianGrid key="g" vertical={false} stroke={c.grid} />,
    <XAxis key="x" dataKey="date" {...AXIS} axisLine={{ stroke: c.border }} interval="preserveStartEnd" minTickGap={28} tickFormatter={day} />,
    <YAxis key="y" {...AXIS} axisLine={false} width={48} tickFormatter={fmt} allowDecimals={allowDecimals} />,
    <Tooltip key="t" {...TOOLTIP} cursor={{ fill: c.hover, stroke: c.border }} labelFormatter={day} formatter={(v: number) => [fmt(v), name]} />,
  ]
  const dot = { r: 3, fill: chartSeries[1], stroke: c.card, strokeWidth: 2 }
  return <Panel title="Daily">
    <Box display="grid" gridTemplateColumns={{ base: '1fr', lg: '1fr 1fr' }} gap="20px">
      <Box role="img" aria-label="Daily cost in US dollars" css={TICKS}>
        <Text fontSize="12px" color="fg.muted" mb="4px">Cost</Text>
        <ResponsiveContainer width="100%" height={160}>
          <BarChart data={daily} margin={MARGIN}>
            {frame(cost, 'Cost')}
            <Bar dataKey="cost_usd" fill={chartSeries[0]} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </Box>
      <Box role="img" aria-label="Daily runs" css={TICKS}>
        <Text fontSize="12px" color="fg.muted" mb="4px">Runs</Text>
        <ResponsiveContainer width="100%" height={160}>
          <LineChart data={daily} margin={MARGIN}>
            {frame(compact, 'Runs', false)}
            <Line type="monotone" dataKey="runs" stroke={chartSeries[1]} strokeWidth={2} dot={daily.length <= 30 ? dot : false}
              activeDot={{ ...dot, r: 5 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </Box>
    </Box>
  </Panel>
}
