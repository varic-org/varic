// THE ```chart PAYLOAD — what a model may write, and what happens when it writes rubbish.
//
// The shape is deliberately the smallest thing that draws: type, title, labels, values.
// It has to be produced by a 35B open-weight model from one paragraph of system prompt,
// which is the same reasoning that made the sources surface three meta-tools instead of
// 192 — a payload with series objects, axis configs and colour overrides would be
// described correctly in the prompt and emitted wrongly by half the roster.
//
// `readChartSpec` is total: every bad input comes back as `{ error }`, never a throw,
// because the fence sits INSIDE an answer and a fence that throws takes the whole
// transcript with it. That is the property this file pins; ChartBlock.tsx itself ships
// untested (no React runner in this app — rulebook scopes vitest to apps/extension),
// so its two branches are asserted on source text, the same split as shape_miss.test.mjs.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'chart-payload-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const CHAT = '../src/pages/DevToolsPage/ChatTab'
const { readChartSpec, chartLabel, sharePercent, MAX_POINTS, MAX_SLICES } = await load(`${CHAT}/chartSpec.ts`, 'chartSpec.mjs')

const GOOD = JSON.stringify({
  type: 'bar',
  title: 'Distinct intercept users, by week',
  labels: ['Aug 25', 'Sep 1', 'Sep 8', 'Sep 15'],
  values: [412, 438, 391, 467],
  unit: 'users',
})

// ── the payload that draws ───────────────────────────────────────────────────

test('the documented payload parses into a spec', () => {
  const read = readChartSpec(GOOD)
  assert.equal(read.error, undefined, read.error)
  assert.deepEqual(read.spec, {
    type: 'bar',
    title: 'Distinct intercept users, by week',
    labels: ['Aug 25', 'Sep 1', 'Sep 8', 'Sep 15'],
    values: [412, 438, 391, 467],
    unit: 'users',
  })
})

test('the three forms are accepted and nothing else is', () => {
  for (const type of ['bar', 'line', 'pie']) {
    const read = readChartSpec(JSON.stringify({ type, title: 'T', labels: ['a'], values: [1] }))
    assert.equal(read.spec?.type, type)
  }
  // A type nobody asked for is a miss, not a silent downgrade to bar: a scatter drawn as
  // bars is a wrong answer rendered confidently.
  const read = readChartSpec(JSON.stringify({ type: 'scatter', title: 'T', labels: ['a'], values: [1] }))
  assert.equal(read.spec, undefined)
  assert.equal(read.error, '"type" must be "bar", "line" or "pie"')
})

// ── pie: parts of one whole, or it is not a pie ──────────────────────────────

const pie = (labels, values, unit) => JSON.stringify({ type: 'pie', title: 'Users by status', labels, values, unit })

test('a pie past six slices is refused — that many is a bar chart', () => {
  const names = n => Array.from({ length: n }, (_, i) => `s${i}`)
  const ones = n => Array.from({ length: n }, () => 1)
  assert.equal(MAX_SLICES, 6)
  assert.equal(readChartSpec(pie(names(7), ones(7))).error, '7 slices is a bar chart, not a pie (limit 6)')
  assert.equal(readChartSpec(pie(names(6), ones(6))).error, undefined)
  // The same seven values are a perfectly good bar chart: the limit is the pie's alone.
  assert.equal(readChartSpec(JSON.stringify({ type: 'bar', title: 'T', labels: names(7), values: ones(7) })).error, undefined)
})

test('a pie with a negative slice is refused, and a bar with one is not', () => {
  assert.equal(readChartSpec(pie(['a', 'b'], [5, -1])).error, 'a pie cannot show a negative value')
  assert.equal(readChartSpec(JSON.stringify({ type: 'bar', title: 'T', labels: ['a', 'b'], values: [5, -1] })).error, undefined)
})

test('a pie of nothing but zeroes is refused — there is no whole', () => {
  assert.equal(readChartSpec(pie(['a', 'b'], [0, 0])).error, 'every value is 0, so there is no whole to divide')
  // One zero among real slices is fine: it keeps its legend row and draws no arc.
  assert.equal(readChartSpec(pie(['a', 'b'], [3, 0])).error, undefined)
})

test('the pie refusals run in order: count, then sign, then sum', () => {
  const seven = Array.from({ length: 7 }, (_, i) => `s${i}`)
  assert.match(readChartSpec(pie(seven, [1, 1, 1, 1, 1, 1, -1])).error, /slices/)
  assert.match(readChartSpec(pie(['a', 'b'], [1, -1])).error, /negative/)
})

test('a share is a percentage to one decimal at most, and a sliver never rounds to nothing', () => {
  assert.equal(sharePercent(1321, 1441), '91.7%')
  assert.equal(sharePercent(120, 1441), '8.3%')
  assert.equal(sharePercent(5, 5), '100%')
  assert.equal(sharePercent(1, 2), '50%')
  assert.equal(sharePercent(0, 10), '0%')
  assert.equal(sharePercent(1, 100000), '<0.1%')
  assert.equal(sharePercent(1, 1000), '0.1%')
  assert.equal(sharePercent(99990, 100000), '>99.9%')
  assert.equal(sharePercent(9994, 10000), '99.9%')
})

// ── the screen-reader sentence ───────────────────────────────────────────────

test('a pie names every slice, its value, its share and the total', () => {
  const { spec } = readChartSpec(pie(['Active', 'Inactive'], [1321, 120], 'users'))
  assert.equal(
    chartLabel(spec),
    'Pie chart: Users by status — Active 1,321 users (91.7%), Inactive 120 users (8.3%). Total 1,441 users',
  )
  const bare = readChartSpec(pie(['Active', 'Inactive'], [3, 1])).spec
  assert.equal(chartLabel(bare), 'Pie chart: Users by status — Active 3 (75%), Inactive 1 (25%). Total 4')
})

test('bar and line labels are what they were before the pie arrived', () => {
  assert.equal(
    chartLabel(readChartSpec(GOOD).spec),
    'Bar chart: Distinct intercept users, by week — 412 users, 438 users, 391 users, 467 users',
  )
  const long = readChartSpec(JSON.stringify({
    type: 'line',
    title: 'T',
    labels: Array.from({ length: 14 }, (_, i) => `p${i}`),
    values: Array.from({ length: 14 }, (_, i) => i * 1000),
  })).spec
  assert.equal(
    chartLabel(long),
    'Line chart: T — 0, 1,000, 2,000, 3,000, 4,000, 5,000, 6,000, 7,000, 8,000, 9,000, 10,000, 11,000, and 2 more',
  )
})

test('unit is optional, and a blank one is dropped rather than rendered', () => {
  const read = readChartSpec(JSON.stringify({ type: 'line', title: 'T', labels: ['a'], values: [1], unit: '  ' }))
  assert.equal(read.spec.unit, undefined)
})

test('labels are coerced from numbers — a model emitting a year as 2026 means "2026"', () => {
  const read = readChartSpec(JSON.stringify({ type: 'line', title: 'T', labels: [2024, 2025], values: [1, 2] }))
  assert.deepEqual(read.spec.labels, ['2024', '2025'])
})

test('a fenced payload with whitespace and a trailing newline still parses', () => {
  assert.equal(readChartSpec(`\n  ${GOOD}\n\n`).error, undefined)
})

// ── every malformed payload degrades, and none of them throws ────────────────

const BAD = {
  'not valid JSON': '{ type: bar, }',
  'a bare string': '"a chart please"',
  'an array': '[1, 2, 3]',
  'null': 'null',
  'empty': '',
  'no type': JSON.stringify({ title: 'T', labels: ['a'], values: [1] }),
  'no title': JSON.stringify({ type: 'bar', labels: ['a'], values: [1] }),
  'blank title': JSON.stringify({ type: 'bar', title: '  ', labels: ['a'], values: [1] }),
  'no labels': JSON.stringify({ type: 'bar', title: 'T', values: [1] }),
  'no values': JSON.stringify({ type: 'bar', title: 'T', labels: ['a'] }),
  'empty labels': JSON.stringify({ type: 'bar', title: 'T', labels: [], values: [] }),
  'lengths disagree': JSON.stringify({ type: 'bar', title: 'T', labels: ['a', 'b'], values: [1] }),
  'a string value': JSON.stringify({ type: 'bar', title: 'T', labels: ['a'], values: ['412'] }),
  'a null value': JSON.stringify({ type: 'bar', title: 'T', labels: ['a', 'b'], values: [1, null] }),
  'NaN by way of Infinity': JSON.stringify({ type: 'bar', title: 'T', labels: ['a'], values: [1e999] }),
  'a nested series object': JSON.stringify({ type: 'bar', title: 'T', series: [{ name: 'x', data: [1] }] }),
  'a label object': JSON.stringify({ type: 'bar', title: 'T', labels: [{ x: 1 }], values: [1] }),
  'an unknown type': JSON.stringify({ type: 'scatter', title: 'T', labels: ['a'], values: [1] }),
  'a seven-slice pie': JSON.stringify({ type: 'pie', title: 'T', labels: [1, 2, 3, 4, 5, 6, 7], values: [1, 1, 1, 1, 1, 1, 1] }),
  'a negative pie': JSON.stringify({ type: 'pie', title: 'T', labels: ['a', 'b'], values: [1, -1] }),
  'an all-zero pie': JSON.stringify({ type: 'pie', title: 'T', labels: ['a', 'b'], values: [0, 0] }),
}

test('every malformed payload returns a reason and never throws', () => {
  for (const [why, src] of Object.entries(BAD)) {
    let read
    assert.doesNotThrow(() => { read = readChartSpec(src) }, `${why} threw`)
    assert.equal(read.spec, undefined, `${why} produced a spec`)
    assert.equal(typeof read.error, 'string', `${why} produced no reason`)
    assert.ok(read.error.length > 0 && read.error.length < 120, `${why}: unusable reason`)
    // The reason is shown to a person under the block, so it reads as a sentence
    // fragment and never as a stack trace or a JSON dump.
    assert.doesNotMatch(read.error, /\bundefined\b|\bobject Object\b|\n/, `${why}: leaked internals`)
  }
})

test('a series longer than the cap is refused — that many points is a table', () => {
  const n = MAX_POINTS + 1
  const read = readChartSpec(JSON.stringify({
    type: 'line',
    title: 'T',
    labels: Array.from({ length: n }, (_, i) => `p${i}`),
    values: Array.from({ length: n }, (_, i) => i),
  }))
  assert.match(read.error, /table/i)
  // …and exactly at the cap it still draws, so the boundary is not off by one.
  assert.equal(readChartSpec(JSON.stringify({
    type: 'line',
    title: 'T',
    labels: Array.from({ length: MAX_POINTS }, (_, i) => `p${i}`),
    values: Array.from({ length: MAX_POINTS }, (_, i) => i),
  })).error, undefined)
})

// ── the component: one series, recharts, and a degraded branch that is a code block ──

const SRC = readFileSync(join(here, `${CHAT}/ChartBlock.tsx`), 'utf8')

test('ChartBlock draws with recharts and only the three forms asked for', () => {
  assert.match(SRC, /from 'recharts'/)
  assert.match(SRC, /\bBarChart\b/)
  assert.match(SRC, /\bLineChart\b/)
  assert.match(SRC, /\bPieChart\b/)
  for (const never of ['RadarChart', 'AreaChart', 'ScatterChart', 'Treemap']) {
    assert.doesNotMatch(SRC, new RegExp(`\\b${never}\\b`), `${never} is a form nobody asked for`)
  }
})

test('a payload it cannot draw falls back to the code block, with a reason', () => {
  assert.match(SRC, /from '\.\/chartSpec'/, 'ChartBlock does not use the shared reader')
  assert.match(SRC, /from '\.\/CodeFence'/, 'the degraded branch is not the ordinary code block')
  assert.match(SRC, /<CodeFence\b/)
  assert.match(SRC, /\berror\b/)
})

test('every colour comes from a repo token — a chart must survive both modes and both palettes', () => {
  // `colors.*` are `var(--color-*)` strings, so recharts is handed a custom property
  // and the light/dark × classic/iris flip happens in CSS. A literal hex here would
  // paint one palette's chart into all four.
  const hexes = [...SRC.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(m => m[0])
  assert.deepEqual(hexes, [], `hard-coded colours: ${hexes.join(', ')}`)
  assert.match(SRC, /colors\.accent/, 'the one series is not painted in the accent hue')
  // The pie is the one form with more than one colour, and it takes the validated
  // `chart.series.*` family by slot — slice i is slot i, never cycled, never reordered.
  assert.match(SRC, /chartSeries\[i\]/, 'a slice is not painted from its own slot')
  assert.doesNotMatch(SRC, /chartSeries\[[^\]]*%/, 'the series palette is being cycled')
  // The slice limit and the palette are one number: a seventh slice has no slot, and a
  // slot index past the family paints with `undefined`.
  const tokens = readFileSync(join(here, '../../../packages/ui/src/theme/tokens/colors.ts'), 'utf8')
  const slots = tokens.match(/export const chartSeries = \[([^\]]*)\]/)[1].split(',')
  assert.equal(slots.length, MAX_SLICES, 'MAX_SLICES and the chart.series family disagree')
  assert.doesNotMatch(SRC, /\.sort\(|\.reverse\(/, 'the renderer reorders the payload')
})

test('the pie is a static donut read from a legend — no pop-out, no sweep, no tab stops', () => {
  assert.match(SRC, /startAngle=\{90\}/)
  assert.match(SRC, /endAngle=\{-270\}/)
  assert.match(SRC, /isAnimationActive=\{false\}/)
  assert.match(SRC, /rootTabIndex=\{-1\}/)
  assert.doesNotMatch(SRC, /paddingAngle|activeShape/)
  // The share shown beside a slice and the one read to a screen reader are one function.
  assert.match(SRC, /\bsharePercent\(/)
})

test('the drawn chart is labelled for a screen reader, values included', () => {
  // A single series carries no legend (the title names it — dataviz), so the aria
  // label is the only non-visual channel and must carry the numbers.
  assert.match(SRC, /role="img"/)
  assert.match(SRC, /aria-label=/)
})

test("the card wears PlanCard's frame — the mockup borrows it deliberately", () => {
  assert.match(SRC, /bg="bg\.surface"/)
  assert.match(SRC, /borderColor="border\.default"/)
  assert.match(SRC, /borderRadius="10px"/)
  assert.match(SRC, /px="14px"/)
  assert.match(SRC, /py="10px"/)
})
