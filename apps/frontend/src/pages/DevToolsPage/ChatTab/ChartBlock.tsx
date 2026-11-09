import { useState } from 'react'
import {
  Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip,
  XAxis, YAxis,
} from 'recharts'
import { Box, Flex, Text, chartSeries } from '@varic/ui'
import { colors } from '../../../design-system'
import { chartLabel, readChartSpec, sharePercent, sum, type ChartSpec } from './chartSpec'
import { CodeFence } from './CodeFence'

// A ```chart fence in an answer, drawn (plan §4, D3a — R411 proposal).
//
// THE PAYLOAD — JSON, five keys, one series, and the prompt paragraph on both planes
// says exactly this:
//
//     ```chart
//     {
//       "type": "bar" | "line" | "pie",
//       "title": "Distinct intercept users, by week",
//       "labels": ["Aug 25", "Sep 1", "Sep 8", "Sep 15"],
//       "values": [412, 438, 391, 467],
//       "unit": "users"
//     }
//     ```
//
// `unit` is optional; `labels` and `values` must be the same length; 60 points is the cap
// (past that the answer wanted a table). Shape rules and the reasons live in chartSpec.ts.
//
// ONE SERIES. A bar or a line paints it in `accent` (the mockup's own choice), and per the
// dataviz skill a single series carries no legend: the card's title names what is plotted.
// A pie is the same series as parts of a whole — a donut read from an always-on legend,
// each slice in its own `chart.series.*` slot (see Donut below).
//
// A PAYLOAD IT CANNOT DRAW IS NOT AN ERROR SCREEN. It renders as the plain code block it
// already was, plus one muted line saying why — the answer around it, and the rest of the
// transcript, are untouched. `readChartSpec` is total, so there is no branch where this
// component gets a value it cannot render.
//
// The chrome is PlanCard's frame on purpose (approved mockup): bg.surface, 1px
// border.default, radius 10, px 14 / py 10, an 11px muted eyebrow over a 13px/650 title.
export function ChartBlock({ source }: { source: string }) {
  const read = readChartSpec(source)
  if (read.spec === undefined) {
    return (
      <Box mt="12px" mb="10px">
        <CodeFence code={source.trim()} lang="json" />
        <Text fontFamily="body" fontSize="12px" color={colors.muted} lineHeight="1.45">
          This chart could not be drawn — {read.error}.
        </Text>
      </Box>
    )
  }
  const { spec } = read
  return (
    <Box
      mt="12px"
      mb="10px"
      w="100%"
      px="14px"
      py="10px"
      bg="bg.surface"
      border="1px solid"
      borderColor="border.default"
      borderRadius="10px"
    >
      <Text fontFamily="body" fontSize="11px" color={colors.muted} lineHeight="1.4">
        Chart
      </Text>
      <Text fontFamily="body" fontSize="13px" fontWeight={650} color={colors.text} lineHeight="1.45">
        {spec.title}
      </Text>
      <Box mt="8px" role="img" aria-label={chartLabel(spec)}>
        {spec.type === 'pie' ? <Donut spec={spec} /> : <Plot spec={spec} />}
      </Box>
    </Box>
  )
}

const HEIGHT = 150
const MARGIN = { top: 8, right: 4, bottom: 0, left: 0 }
const TOOLTIP = {
  contentStyle: {
    background: colors.cardBg,
    border: `1px solid ${colors.border}`,
    borderRadius: '6px',
    fontSize: '12px',
  },
  labelStyle: { color: colors.muted },
  itemStyle: { color: colors.text },
}

// Axis and mark specs come from the dataviz skill: bars capped at 24px with a 4px rounded
// data-end square to the baseline, a 2px line with ≥8px dots ringed in the surface colour
// so they stay legible where they cross, horizontal hairline gridlines only, and recessive
// muted axis ink. Every colour is a CSS custom property, so recharts inherits the palette.
function Plot({ spec }: { spec: ChartSpec }) {
  const data = spec.labels.map((label, i) => ({ label, value: spec.values[i] }))
  const axis = { tick: { fill: colors.muted, fontSize: 11 }, tickLine: false }
  const tooltip = (
    <Tooltip
      key="tooltip"
      cursor={{ fill: colors.rowHover, stroke: colors.border }}
      {...TOOLTIP}
      formatter={(v: number) => [`${v.toLocaleString()}${spec.unit ? ` ${spec.unit}` : ''}`, spec.title]}
    />
  )
  const frame = [
    <CartesianGrid key="grid" vertical={false} stroke={colors.rowBorder} />,
    <XAxis key="x" dataKey="label" {...axis} axisLine={{ stroke: colors.border }} interval="preserveStartEnd" />,
    <YAxis key="y" {...axis} axisLine={false} width={48} tickFormatter={(v: number) => v.toLocaleString()} />,
    tooltip,
  ]
  return (
    <ResponsiveContainer width="100%" height={HEIGHT}>
      {spec.type === 'bar' ? (
        <BarChart data={data} margin={MARGIN}>
          {frame}
          <Bar dataKey="value" fill={colors.accent} radius={[4, 4, 0, 0]} maxBarSize={24} />
        </BarChart>
      ) : (
        <LineChart data={data} margin={MARGIN}>
          {frame}
          <Line
            type="monotone"
            dataKey="value"
            stroke={colors.accent}
            strokeWidth={2}
            dot={{ r: 4, fill: colors.accent, stroke: colors.cardBg, strokeWidth: 2 }}
            activeDot={{ r: 5, fill: colors.accent, stroke: colors.cardBg, strokeWidth: 2 }}
          />
        </LineChart>
      )}
    </ResponsiveContainer>
  )
}

const LEGEND_TEXT = { fontFamily: 'body', fontSize: '12px', lineHeight: '1.4' } as const

// Parts of one whole. Slices run in PAYLOAD order, clockwise from 12 o'clock, and slice i
// takes `chartSeries[i]` — the family is validated as an ordered sequence (neighbours stay
// apart under colour blindness), so sorting or cycling here would undo that. The numbers
// are read from the legend, never off the ring: no slice labels, and no text in a slice
// colour. A zero slice keeps its legend row and draws no arc; `minAngle` keeps a real but
// tiny one visible. Each sector is ringed 2px in the surface colour, which is what
// separates neighbours — no angular padding on top of it. A lone slice has no neighbour,
// and the ring would cut a notch into a full circle at 12 o'clock, so it goes unringed.
function Donut({ spec }: { spec: ChartSpec }) {
  const [active, setActive] = useState<number | null>(null)
  const total = sum(spec.values)
  const unit = spec.unit ? ` ${spec.unit}` : ''
  const data = spec.labels.map((label, i) => ({ label, value: spec.values[i] }))
  const whole = total.toLocaleString()
  const drawn = spec.values.filter(v => v !== 0).length
  return (
    <Flex wrap="wrap" align="center" gap="20px">
      <Box
        position="relative"
        w={`${HEIGHT}px`}
        h={`${HEIGHT}px`}
        flexShrink={0}
        css={{
          '& .recharts-sector': { transition: 'opacity 120ms' },
          '& .recharts-layer, & .recharts-sector, & .recharts-surface': { outline: 'none' },
        }}
      >
        {whole.length <= 9 && (
          <Flex position="absolute" inset={0} direction="column" align="center" justify="center" pointerEvents="none">
            <Text fontFamily="body" fontSize="15px" fontWeight={650} color="fg.default" lineHeight="1.2">
              {whole}
            </Text>
            {spec.unit && spec.unit.length <= 12 && (
              <Text fontFamily="body" fontSize="11px" color="fg.muted" lineHeight="1.3">
                {spec.unit}
              </Text>
            )}
          </Flex>
        )}
        <PieChart width={HEIGHT} height={HEIGHT}>
          <Tooltip
            {...TOOLTIP}
            formatter={(v: number, name: string) => [`${v.toLocaleString()}${unit} · ${sharePercent(v, total)}`, name]}
          />
          <Pie
            data={data}
            dataKey="value"
            nameKey="label"
            innerRadius={42}
            outerRadius={66}
            startAngle={90}
            endAngle={-270}
            minAngle={3}
            stroke={colors.cardBg}
            strokeWidth={drawn > 1 ? 2 : 0}
            isAnimationActive={false}
            rootTabIndex={-1}
            onMouseEnter={(_, i) => setActive(i)}
            onMouseLeave={() => setActive(null)}
          >
            {data.map((d, i) => (
              <Cell key={d.label + i} fill={chartSeries[i]} opacity={active === null || active === i ? 1 : 0.4} />
            ))}
          </Pie>
        </PieChart>
      </Box>
      <Box
        flex="1 1 180px"
        minW={0}
        maxW="320px"
        display="grid"
        gridTemplateColumns="10px minmax(0,1fr) auto 48px"
        columnGap="8px"
        rowGap="6px"
      >
        {data.map((d, i) => (
          <Box
            key={d.label + i}
            display="grid"
            gridColumn="1 / -1"
            gridTemplateColumns="subgrid"
            alignItems="center"
            borderRadius="4px"
            bg={active === i ? 'bg.hover' : 'transparent'}
            onMouseEnter={() => setActive(i)}
            onMouseLeave={() => setActive(null)}
          >
            <Box w="10px" h="10px" borderRadius="2px" bg={chartSeries[i]} />
            <Text {...LEGEND_TEXT} color="fg.default" truncate title={d.label}>
              {d.label}
            </Text>
            <Text {...LEGEND_TEXT} color="fg.default" textAlign="right" fontVariantNumeric="tabular-nums">
              {d.value.toLocaleString()}
            </Text>
            <Text {...LEGEND_TEXT} color="fg.muted" textAlign="right" fontVariantNumeric="tabular-nums">
              {sharePercent(d.value, total)}
            </Text>
          </Box>
        ))}
      </Box>
    </Flex>
  )
}
