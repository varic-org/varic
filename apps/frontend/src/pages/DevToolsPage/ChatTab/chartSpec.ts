// THE ```chart PAYLOAD — read, validated, and never thrown from.
//
// A leaf: imports nothing, so a node suite can transpile it alone (chart_payload.test.mjs)
// and ChartBlock.tsx holds only drawing.
//
// The shape is documented once, here and in ChartBlock's docstring, because a system
// prompt paragraph on both planes has to describe it to every model in the roster —
// including 35B open-weight endpoints. That is why there is no `series[]`, no axis
// config, no colour override and no form beyond bar, line and pie: the payload a
// prompt can describe in four lines is the payload a small model emits correctly. The
// sources catalog made the same trade (three meta-tools, not 192 tools).
//
//   {
//     "type": "bar" | "line" | "pie",
//     "title": "Distinct intercept users, by week",
//     "labels": ["Aug 25", "Sep 1", "Sep 8", "Sep 15"],
//     "values": [412, 438, 391, 467],
//     "unit": "users"            // optional
//   }
//
// ONE SERIES, deliberately: `labels` and `values`, nothing nested. A bar or a line paints
// it in `accent`, and a question that needs two measures gets two charts or the table that
// already renders.
//
// A PIE is the same one series read as parts of a whole — labels are slice names, values
// are slice sizes — and the only form that needs more than one colour. It takes the
// `chart.series.1…6` tokens (@varic/ui `chartSeries`), a categorical family that passes
// the dataviz validator the `type.*` badge tones failed. Six tokens is why six slices is
// the limit: slice i takes slot i and nothing cycles. The three pie-only refusals below
// are the cases where the picture would lie — a part that is negative, or no whole at all.

export const MAX_POINTS = 60
export const MAX_SLICES = 6

export type ChartSpec = {
  type: 'bar' | 'line' | 'pie'
  title: string
  labels: string[]
  values: number[]
  unit?: string
}

/** Either a spec or the one-fragment reason it could not be drawn. Never both, never a throw. */
export type ChartRead = { spec: ChartSpec; error?: undefined } | { spec?: undefined; error: string }

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v)

/** A label may arrive as a number (`2026`) or a boolean — anything scalar means its text. */
const asLabel = (v: unknown): string | null =>
  typeof v === 'string' ? v
    : typeof v === 'number' && Number.isFinite(v) ? String(v)
      : typeof v === 'boolean' ? String(v)
        : null

export function readChartSpec(source: string): ChartRead {
  let raw: unknown
  try {
    raw = JSON.parse(source)
  } catch {
    return { error: 'the block is not valid JSON' }
  }
  if (!isRecord(raw)) return { error: 'the block is not a JSON object' }

  const type = raw.type
  if (type !== 'bar' && type !== 'line' && type !== 'pie') {
    return { error: '"type" must be "bar", "line" or "pie"' }
  }

  const title = typeof raw.title === 'string' ? raw.title.trim() : ''
  if (!title) return { error: 'it has no "title" saying what is plotted' }

  if (!Array.isArray(raw.labels) || raw.labels.length === 0) {
    return { error: '"labels" must be a non-empty list of names' }
  }
  if (!Array.isArray(raw.values) || raw.values.length === 0) {
    return { error: '"values" must be a non-empty list of numbers' }
  }
  if (raw.labels.length !== raw.values.length) {
    return { error: `it has ${raw.labels.length} labels and ${raw.values.length} values` }
  }
  if (raw.labels.length > MAX_POINTS) {
    return { error: `${raw.labels.length} points is a table, not a chart (limit ${MAX_POINTS})` }
  }

  const labels: string[] = []
  for (const l of raw.labels) {
    const text = asLabel(l)
    if (text === null) return { error: 'every entry in "labels" must be a name' }
    labels.push(text)
  }

  const values: number[] = []
  for (const v of raw.values) {
    if (typeof v !== 'number' || !Number.isFinite(v)) {
      return { error: 'every entry in "values" must be a number' }
    }
    values.push(v)
  }

  if (type === 'pie') {
    if (values.length > MAX_SLICES) {
      return { error: `${values.length} slices is a bar chart, not a pie (limit ${MAX_SLICES})` }
    }
    if (values.some(v => v < 0)) return { error: 'a pie cannot show a negative value' }
    if (sum(values) === 0) return { error: 'every value is 0, so there is no whole to divide' }
  }

  const unit = typeof raw.unit === 'string' && raw.unit.trim() ? raw.unit.trim() : undefined
  return { spec: { type, title, labels, values, unit } }
}

export const sum = (values: number[]): number => values.reduce((a, b) => a + b, 0)

/** A slice's share of the whole: one decimal at most (`91.7%`, `100%`). A non-zero sliver
    reads `<0.1%` rather than rounding away to a `0%` it is not, and a slice that is nearly
    everything reads `>99.9%` rather than rounding up to a `100%` it is not. */
export function sharePercent(value: number, total: number): string {
  const share = (value / total) * 100
  if (value !== 0 && share < 0.1) return '<0.1%'
  if (value !== total && share >= 99.95) return '>99.9%'
  return `${share.toFixed(1).replace(/\.0$/, '')}%`
}

/** The screen-reader sentence — it names the form, the subject and the numbers. For a bar
    or a line it is the only non-visual channel (a single series carries no legend), and a
    long series is summarised rather than read out in full. A pie is at most six slices, so
    every one is named with its value and share, then the whole. */
export function chartLabel(spec: ChartSpec): string {
  const unit = spec.unit ? ` ${spec.unit}` : ''
  if (spec.type === 'pie') {
    const total = sum(spec.values)
    const slices = spec.labels.map((label, i) =>
      `${label} ${spec.values[i].toLocaleString()}${unit} (${sharePercent(spec.values[i], total)})`)
    return `Pie chart: ${spec.title} — ${slices.join(', ')}. Total ${total.toLocaleString()}${unit}`
  }
  const shown = spec.values.slice(0, 12).map(v => `${v.toLocaleString()}${unit}`)
  const tail = spec.values.length > shown.length ? `, and ${spec.values.length - shown.length} more` : ''
  return `${spec.type === 'bar' ? 'Bar' : 'Line'} chart: ${spec.title} — ${shown.join(', ')}${tail}`
}
