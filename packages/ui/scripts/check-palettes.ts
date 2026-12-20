/**
 * Palette × color-mode cascade check.
 *
 * The appearance system resolves entirely in CSS: two palettes (classic/iris)
 * crossed with two modes (light/dark), selected by a `data-palette` attribute and
 * next-themes' class on <html>. Nothing in the app reads those values in JS, so a
 * mistake — a condition that never matches, or one that loses the cascade to
 * `:root` — produces no error anywhere. It just quietly paints the wrong palette.
 *
 * This flattens the real token CSS through the same stylis pipeline emotion uses
 * at runtime, then resolves the cascade (specificity, then source order) for each
 * of the four combinations and asserts the winner.
 *
 * Run: npm run check:palettes
 */
import { system } from '../src/theme/system'
import { chartSeries } from '../src/theme/tokens/colors'
import { serializeStyles } from '@emotion/serialize'
import { compile, serialize, stringify, middleware, prefixer } from 'stylis'
import { readFileSync } from 'node:fs'
// The desktop shell's own pages are plain Node outside the workspace and cannot import a
// token, so they carry copies. Bundled in from here, so the copy is checked at the source.
import { colours as shellColours } from '../../../apps/desktop/lib/backend/page.js'

interface Rule {
  selector: string
  decls: Record<string, string>
  order: number
}

function flatten(): Rule[] {
  const tokenCss = (system as unknown as { getTokenCss: () => object }).getTokenCss()
  const serialized = serializeStyles([tokenCss as never], {} as never, undefined)
  const css = serialize(compile(serialized.styles), middleware([prefixer, stringify]))

  const rules: Rule[] = []
  let order = 0
  for (const chunk of css.split('}')) {
    const [rawSelector, body] = chunk.split('{')
    if (!rawSelector || !body) continue
    const decls: Record<string, string> = {}
    for (const decl of body.split(';')) {
      const idx = decl.indexOf(':')
      if (idx === -1) continue
      decls[decl.slice(0, idx).trim()] = decl.slice(idx + 1).trim()
    }
    // A comma-separated selector list is one rule per selector for cascade purposes.
    for (const selector of rawSelector.split(',')) {
      const s = selector.trim()
      if (s && !s.startsWith('@')) rules.push({ selector: s, decls, order: order++ })
    }
  }
  return rules
}

/** [ids, classes+attributes+pseudo-classes, elements] — enough for these selectors. */
function specificity(selector: string): number {
  const ids = (selector.match(/#[\w-]+/g) ?? []).length
  const classes =
    (selector.match(/\.[\w-]+/g) ?? []).length +
    (selector.match(/\[[^\]]+\]/g) ?? []).length +
    (selector.match(/:[\w-]+/g) ?? []).filter(p => !p.startsWith(':where')).length
  return ids * 100 + classes * 10
}

/** Does this selector match an <html> carrying these attributes? */
function matches(selector: string, palette: string, mode: string): boolean {
  // Only single-element selectors on the root are relevant; anything with a
  // descendant combinator targets a nested element and cannot style :root.
  if (/\s/.test(selector.replace(/\[[^\]]*\]/g, ''))) return false
  for (const attr of selector.match(/\[[^\]]+\]/g) ?? []) {
    const m = attr.match(/\[([\w-]+)=?([^\]]*)\]/)
    if (!m) return false
    const [, name, value] = m
    if (name === 'data-palette' && value !== palette) return false
    if (name === 'data-theme' && value !== mode) return false
    if (name !== 'data-palette' && name !== 'data-theme') return false
  }
  for (const cls of selector.match(/\.[\w-]+/g) ?? []) {
    const name = cls.slice(1)
    if (name === 'dark' && mode !== 'dark') return false
    if (name === 'light' && mode !== 'light') return false
    if (name !== 'dark' && name !== 'light') return false
  }
  return true
}

function resolve(rules: Rule[], prop: string, palette: string, mode: string): string | undefined {
  let winner: { value: string; spec: number; order: number } | undefined
  for (const rule of rules) {
    const value = rule.decls[prop]
    if (value === undefined) continue
    if (!matches(rule.selector, palette, mode)) continue
    const spec = specificity(rule.selector)
    if (!winner || spec > winner.spec || (spec === winner.spec && rule.order > winner.order)) {
      winner = { value, spec, order: rule.order }
    }
  }
  return winner?.value
}

const rules = flatten()
const prefix = Object.keys(rules[0]?.decls ?? {})[0]?.startsWith('--chakra') ? '--chakra' : '--colors'
const varName = (token: string) => `${prefix === '--chakra' ? '--chakra-colors' : '--colors'}-${token}`

// Every expectation below is a decision someone made on purpose. If one fails,
// the palette wiring is wrong — not the expectation.
const cases: { label: string; token: string; palette: string; mode: string; expected: string }[] = [
  { label: 'classic light accent stays Gallery Warm green', token: 'accent-solid', palette: 'classic', mode: 'light', expected: '#3D7A58' },
  { label: 'classic dark accent stays green', token: 'accent-solid', palette: 'classic', mode: 'dark', expected: '#4A9470' },
  { label: 'iris light accent is indigo', token: 'accent-solid', palette: 'iris', mode: 'light', expected: '#5E5CE6' },
  { label: 'iris dark accent is periwinkle', token: 'accent-solid', palette: 'iris', mode: 'dark', expected: '#7D7AFF' },
  { label: 'iris dark canvas is neutral-deep, not green-black', token: 'bg-canvas', palette: 'iris', mode: 'dark', expected: '#0F1017' },
  { label: 'classic dark canvas unchanged', token: 'bg-canvas', palette: 'classic', mode: 'dark', expected: '#0F1113' },
  // The contrast decision: white on iris-dark's accent is ~2.6:1 and fails, so
  // that one combination paints ink instead. A regression here is a11y, not taste.
  { label: 'iris dark paints INK on accent (white would fail contrast)', token: 'fg-on-accent', palette: 'iris', mode: 'dark', expected: '#101040' },
  { label: 'iris light paints white on accent', token: 'fg-on-accent', palette: 'iris', mode: 'light', expected: '#FFFFFF' },
  { label: 'classic keeps its off-white on accent', token: 'fg-on-accent', palette: 'classic', mode: 'light', expected: '#F4F5F6' },
  // Every filled button carries light text, dark mode included.
  { label: 'iris dark button is the deeper indigo', token: 'button-solid', palette: 'iris', mode: 'dark', expected: '#5E5CE6' },
  { label: 'iris dark button text is white', token: 'button-fg', palette: 'iris', mode: 'dark', expected: '#FFFFFF' },
  { label: 'iris dark danger button is the deeper red', token: 'button-danger', palette: 'iris', mode: 'dark', expected: '#D33338' },
  { label: 'classic dark button is the deeper green', token: 'button-solid', palette: 'classic', mode: 'dark', expected: '#3D7A58' },
  { label: 'classic dark button text stays off-white', token: 'button-fg', palette: 'classic', mode: 'dark', expected: '#F4F5F6' },
  // The focus ring was a hard-coded green rgba; under iris it must follow the palette.
  { label: 'focus ring follows iris, not the old hard-coded green', token: 'focus-ring-alpha', palette: 'iris', mode: 'light', expected: 'rgba(94,92,230,0.32)' },
  { label: 'focus ring stays green on classic', token: 'focus-ring-alpha', palette: 'classic', mode: 'light', expected: 'rgba(78,139,110,0.35)' },
  // Chat modes carry their OWN tones (2026-08-16). All four combinations are listed
  // because the failure this guards is a mode tone defined for one scheme only —
  // and because the browser gate can only ever exercise the palette it boots in.
  { label: 'classic light Plan is warm dusty denim, not azure', token: 'mode-plan-solid', palette: 'classic', mode: 'light', expected: '#3E5687' },
  { label: 'classic dark Plan lifts value but holds saturation (warm, not muddy)', token: 'mode-plan-solid', palette: 'classic', mode: 'dark', expected: '#7D97C9' },
  { label: 'iris light Plan is deep slate — clears the indigo accent on saturation, not hue', token: 'mode-plan-solid', palette: 'iris', mode: 'light', expected: '#345383' },
  { label: 'iris dark Plan is dusty steel — clears the periwinkle accent on saturation', token: 'mode-plan-solid', palette: 'iris', mode: 'dark', expected: '#7C9AD4' },
  { label: 'classic light Review is terracotta, not safety orange', token: 'mode-review-solid', palette: 'classic', mode: 'light', expected: '#A45134' },
  { label: 'classic dark Review is burnt amber, lifted for graphite', token: 'mode-review-solid', palette: 'classic', mode: 'dark', expected: '#D98C64' },
  { label: 'iris light Review is terracotta, deepened for the near-white ground', token: 'mode-review-solid', palette: 'iris', mode: 'light', expected: '#9E4F2E' },
  { label: 'iris dark Review is burnt amber, not neon', token: 'mode-review-solid', palette: 'iris', mode: 'dark', expected: '#DE9264' },
  // Review must never BE the warning tone — the borrowed-semantic mistake this family
  // exists to avoid. Same palette, same mode, different value.
  // #8A5D00, not #B8801F: the old amber was 2.97:1 on its own warning.subtle and failed
  // both the 4.5:1 text floor AND the 3:1 non-text floor, in the palette that ships as the
  // default. The check this line makes is unchanged — Review is still not warning.
  { label: 'Review is not warning (classic light)', token: 'warning-solid', palette: 'classic', mode: 'light', expected: '#8A5D00' },
  { label: 'Review is not warning (iris dark)', token: 'warning-solid', palette: 'iris', mode: 'dark', expected: '#F0C000' },
  // The pill is a SOLID fill, so each mode needs ink that survives it. iris-dark is the
  // combination where off-white fails, exactly as it does for the accent.
  { label: 'classic light Plan pill takes off-white', token: 'mode-plan-fg', palette: 'classic', mode: 'light', expected: '#F4F5F6' },
  { label: 'iris dark Plan pill takes INK (off-white would fail)', token: 'mode-plan-fg', palette: 'iris', mode: 'dark', expected: '#0C1526' },
  { label: 'classic dark Review pill takes INK', token: 'mode-review-fg', palette: 'classic', mode: 'dark', expected: '#2A150A' },
  // The BRAND is not the accent: the mark and the loader are indigo whichever palette was
  // picked (the owner's call, 2026-12-05). Classic's accent stays green; its brand does not.
  { label: 'brand is indigo on a light ground under iris', token: 'brand-solid', palette: 'iris', mode: 'light', expected: '#5E5CE6' },
  { label: 'brand is the SAME indigo under classic light', token: 'brand-solid', palette: 'classic', mode: 'light', expected: '#5E5CE6' },
  { label: 'brand lifts for a dark ground under iris', token: 'brand-solid', palette: 'iris', mode: 'dark', expected: '#7D7AFF' },
  { label: 'brand is the SAME lifted indigo under classic dark', token: 'brand-solid', palette: 'classic', mode: 'dark', expected: '#7D7AFF' },
  // Chart series are ONE light set and ONE dark set for both palettes — `fixed()` tokens
  // carry no iris value, so under iris they must fall through to the base/_dark rule
  // rather than resolve to nothing. All four combinations, first slot and a later one.
  { label: 'chart series 1 is blue on classic light', token: 'chart-series-1', palette: 'classic', mode: 'light', expected: '#2A78D6' },
  { label: 'chart series 1 lifts for classic dark', token: 'chart-series-1', palette: 'classic', mode: 'dark', expected: '#3987E5' },
  { label: 'chart series 1 falls through to the light set under iris', token: 'chart-series-1', palette: 'iris', mode: 'light', expected: '#2A78D6' },
  { label: 'chart series 1 falls through to the dark set under iris', token: 'chart-series-1', palette: 'iris', mode: 'dark', expected: '#3987E5' },
  { label: 'chart series 4 is amber on classic light', token: 'chart-series-4', palette: 'classic', mode: 'light', expected: '#C88805' },
  { label: 'chart series 4 on classic dark', token: 'chart-series-4', palette: 'classic', mode: 'dark', expected: '#C98500' },
  { label: 'chart series 4 falls through to the light set under iris', token: 'chart-series-4', palette: 'iris', mode: 'light', expected: '#C88805' },
  { label: 'chart series 4 falls through to the dark set under iris', token: 'chart-series-4', palette: 'iris', mode: 'dark', expected: '#C98500' },
]

let failed = 0
for (const c of cases) {
  const actual = resolve(rules, varName(c.token), c.palette, c.mode)
  const ok = actual?.toLowerCase() === c.expected.toLowerCase()
  if (!ok) failed++
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${c.palette}/${c.mode}  ${c.label}`)
  if (!ok) console.log(`      expected ${c.expected}, resolved ${actual ?? '(no rule matched)'}`)
}

// `chartSeries` hands app code these tokens as hand-spelled `var(--…)` strings; a name
// the theme does not emit paints nothing and raises nothing.
chartSeries.forEach((ref, i) => {
  const ok = ref === `var(${varName(`chart-series-${i + 1}`)})` && resolve(rules, varName(`chart-series-${i + 1}`), 'classic', 'light') !== undefined
  if (!ok) failed++
  console.log(`${ok ? 'PASS' : 'FAIL'}  chartSeries[${i}] names an emitted variable (${ref})`)
})

// HAND COPIES of tokens, held where no stylesheet reaches. Each is checked against the token
// it mirrors, resolved the same way as above: a token that moves fails here until the copy
// follows. (A copy drifted once already: the shell's Classic button was #4a7c59.)
let copies = 0
function copyOf(where: string, field: string, actual: string | undefined, token: string, palette: string, mode: string) {
  copies++
  const expected = resolve(rules, varName(token), palette, mode)
  const ok = !!actual && actual.toLowerCase() === expected?.toLowerCase()
  if (!ok) failed++
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${palette}/${mode}  ${where} ${field} is ${token}`)
  if (!ok) console.log(`      token resolves to ${expected ?? '(no rule matched)'}, the copy says ${actual ?? '(nothing)'}`)
}

// apps/desktop/lib/backend/page.js `colours`: the window before its first page, the boot
// page, the server chooser, the version block, "can't reach".
const SHELL: Record<string, string> = {
  bg: 'bg-canvas', fg: 'fg-default', muted: 'fg-muted', fill: 'bg-hover', soft: 'border-default',
  button: 'button-solid', onButton: 'button-fg', danger: 'danger-solid', brand: 'brand-solid',
}
for (const palette of ['iris', 'classic']) {
  for (const mode of ['light', 'dark']) {
    const copy = shellColours(mode === 'dark', palette) as Record<string, string>
    for (const [field, token] of Object.entries(SHELL)) copyOf('desktop shell', field, copy[field], token, palette, mode)
    for (const field of Object.keys(copy)) {
      if (!(field in SHELL)) { copies++; failed++; console.log(`FAIL  ${palette}/${mode}  desktop shell ${field} mirrors no token named here`) }
    }
  }
}

// services/backend/devtools/mailer.py EMAIL_COLOURS: mail is drawn on white, in the default
// palette's light values. Run from the repo root (npm run check:palettes).
const MAIL: Record<string, string> = { accent: 'accent-solid', on_accent: 'fg-on-accent', text: 'fg-default', muted: 'fg-muted' }
const mailTable = readFileSync('services/backend/devtools/mailer.py', 'utf8').match(/^EMAIL_COLOURS = \{([^}]*)\}/m)?.[1] ?? ''
const mail = Object.fromEntries([...mailTable.matchAll(/'(\w+)':\s*'(#[0-9A-Fa-f]{6})'/g)].map(m => [m[1], m[2]]))
for (const [field, token] of Object.entries(MAIL)) copyOf('email', field, mail[field], token, 'iris', 'light')

// VaricLoader is plain SVG, usable with no provider around it, so it names the brand variable
// by hand and carries the light-ground value as its fallback.
{
  copies++
  const want = `var(${varName('brand-solid')}, ${resolve(rules, varName('brand-solid'), 'iris', 'light')})`
  const ok = readFileSync('packages/ui/src/components/VaricLoader.tsx', 'utf8').includes(`'${want}'`)
  if (!ok) failed++
  console.log(`${ok ? 'PASS' : 'FAIL'}  VaricLoader fills its brand variant with ${want}`)
}

const total = cases.length + chartSeries.length + copies
console.log(
  failed === 0
    ? `\nAll ${total} palette cascade checks passed.`
    : `\n${failed} of ${total} palette cascade checks FAILED.`,
)
process.exit(failed === 0 ? 0 : 1)
