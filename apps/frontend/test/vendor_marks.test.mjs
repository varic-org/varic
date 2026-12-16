// A VENDOR'S LOGO IS A FACT ABOUT SOMEONE ELSE, so it is checked rather than trusted.
//
// This file is what lets a new mark ship without a design review. Its precedent is
// `apps/extension/src/panel/__tests__/panelIcons.test.ts`, written after a placeholder ring shipped
// for months as the product's own logo in the first thing a customer looks at. The same
// three failures are available here and none of them goes red on its own:
//
//   1. THE PATH DRIFTS FROM THE ARTWORK. A 4KB `d` copied into a TS constant is a copy;
//      the vendor rebrands, the archival `.svg` is updated, and the app keeps drawing last
//      year's logo with nothing anywhere failing. So the constant is compared to the file,
//      character for character.
//   2. THE MARK BRINGS ITS OWN PALETTE. A path carrying `fill="#4A154B"`, an `<image>`, or
//      a `data:` URI paints itself in one colour in both themes — and, worse, paints itself
//      in the brand colour on a credential the vendor has just REJECTED, which is the one
//      thing `markTone` exists to prevent.
//   3. THE BRAND COLOUR IS INVISIBLE. Slack's real aubergine is #4A154B; on a near-black
//      canvas it is a smudge. Every tint therefore states both modes and each is measured
//      against the real canvases of both palettes.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, existsSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { loadDir } from '../test-support/ts_dir.mjs'

// Paths are literal and RELATIVE TO THIS FILE, never assembled from a repo-root constant:
// `orchestrator.tests.test_source_path_refs` resolves the literal a node test reads against
// the test's own directory, and one it cannot resolve is a source file this suite could
// silently stop reading after a move.
const here = dirname(fileURLToPath(import.meta.url))
const MARK_DIR = join(here, '../../../packages/ui/src/components/vendorMarks')
const ARCHIVE_DIR = join(here, '../../../packages/ui/src/assets/brand/vendor')
// The engine's preset fact sheets — one file per server Browse offers. A mark may belong to
// one of these instead of a card: the card list is TypeScript, the preset list is the
// engine's, and both are consumers a mark can be reached from.
const PRESET_DIR = join(here, '../../../services/integrations/mcp')
// A database engine the registry serves is one file here (MySQL): the Engine list draws its mark.
const ENGINE_DIR = join(here, '../../../services/integrations/database')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'vendor-marks-test-'))

async function load(abs, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(abs, 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

// The canvases a mark actually sits on: two palettes (classic, iris) × two modes, from
// `packages/ui/src/theme/tokens/colors.ts`. Checking only white would pass a colour that
// vanishes on iris's off-white, and only #0F1113 would pass one that vanishes on iris dark.
const LIGHT_CANVAS = ['#FFFFFF', '#FAFAFC']
const DARK_CANVAS = ['#0F1113', '#0F1017']
// 3:1 is WCAG's threshold for a NON-TEXT element that carries meaning. A mark is not body
// copy, but "which vendor is this" is information, so it does not get to be decorative.
const MIN_RATIO = 3

function luminance(hex) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex)
  assert.ok(m, `${hex} is not a 6-digit hex colour`)
  const [r, g, b] = [0, 2, 4].map(i => {
    const c = parseInt(m[1].slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

/** The single `d` out of a one-path archival SVG. */
function archivalPath(svg) {
  const all = [...svg.matchAll(/\sd="([^"]+)"/g)]
  assert.equal(all.length, 1, 'the archival SVG must hold exactly one path')
  return all[0][1]
}

const files = readdirSync(MARK_DIR)
  .filter(f => f.endsWith('.ts') && f !== 'types.ts' && f !== 'index.ts')
  .sort()

const barrel = readFileSync(
  join(here, '../../../packages/ui/src/components/vendorMarks/index.ts'), 'utf8')
// THE DIRECTORY, not one file — see `test-support/ts_dir.mjs`.
const CATALOG_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog')
const catalog = await loadDir(CATALOG_DIR)

test('there is at least one vendor mark, and the barrel names every one of them', () => {
  assert.ok(files.length > 0, 'no vendor marks at all — the wave-1 set is missing')
  for (const f of files) {
    const id = f.replace(/\.ts$/, '')
    assert.match(barrel, new RegExp(`from '\\./${id}'`),
      `${id}.ts exists but the barrel does not export it — a mark nothing can reach`)
  }
})

for (const file of files) {
  const id = file.replace(/\.ts$/, '')

  test(`${id}: the constant IS the archival artwork, character for character`, async () => {
    const mod = await load(join(MARK_DIR, file), `${id}.mjs`)
    const def = Object.values(mod)[0]
    const archive = join(ARCHIVE_DIR, `${id}.svg`)

    assert.equal(def.id, id, 'the def\'s id disagrees with its filename')
    assert.ok(existsSync(archive),
      `no archival original at assets/brand/vendor/${id}.svg — nothing to check the copy against`)

    const svg = readFileSync(archive, 'utf8')
    assert.match(svg, /viewBox="0 0 24 24"/,
      'the archival SVG is not on a 0 0 24 24 viewBox, so the inline copy is not either')
    // THE REGRESSION THIS FILE EXISTS FOR. Everything else here can be re-derived; this
    // cannot, because a drifted path renders perfectly and is simply the wrong logo.
    assert.equal(def.path, archivalPath(svg),
      `${id}'s inline path has drifted from its archival SVG`)
  })

  test(`${id}: the mark is monochrome and brings no palette of its own`, async () => {
    const mod = await load(join(MARK_DIR, file), `${id}.mjs`)
    const def = Object.values(mod)[0]
    for (const banned of ['fill=', '<image', 'data:']) {
      assert.ok(!def.path.includes(banned),
        `${id}'s path contains ${banned} — it would paint itself, ignoring markTone`)
    }
    assert.ok(def.source.trim(), `${id} does not say where its artwork came from`)
    assert.ok(def.retrieved.trim(), `${id} does not say when its artwork was retrieved`)
    const svg = readFileSync(join(ARCHIVE_DIR, `${id}.svg`), 'utf8')
    assert.match(svg, /<!--[\s\S]*-->/,
      `${id}.svg carries no provenance comment — an unattributed logo cannot be re-checked`)
    assert.ok(svg.includes(def.source), `${id}.svg does not record the source URL the def claims`)
    assert.ok(svg.includes(def.retrieved), `${id}.svg does not record the retrieval date the def claims`)
  })

  test(`${id}: a full-colour logo, if it has one, IS the vendor's file, path for path`, async () => {
    const mod = await load(join(MARK_DIR, file), `${id}.mjs`)
    const def = Object.values(mod)[0]
    const archive = join(ARCHIVE_DIR, `${id}.color.svg`)
    if (!def.color) {
      assert.ok(!existsSync(archive), `${id}.color.svg is archived but the def never draws it`)
      return
    }
    assert.ok(existsSync(archive), `no archival original at assets/brand/vendor/${id}.color.svg`)
    const svg = readFileSync(archive, 'utf8')
    assert.ok(svg.includes(def.source) && svg.includes(def.retrieved.slice(0, 4)),
      `${id}.color.svg does not record where it came from`)
    assert.ok(svg.includes(`viewBox="${def.color.viewBox}"`), `${id}: the colour viewBox drifted`)
    const art = [...svg.matchAll(/<path d="([^"]+)" fill="(#[0-9A-Fa-f]{6})"/g)].map(m => ({ fill: m[2], d: m[1] }))
    assert.deepEqual(def.color.paths, art, `${id}'s colour paths have drifted from its archival SVG`)
  })

  test(`${id}: its brand colour is legible in both modes and both palettes`, async () => {
    const mod = await load(join(MARK_DIR, file), `${id}.mjs`)
    const def = Object.values(mod)[0]
    if (!def.tint) return // achromatic on purpose — it promotes to fg.default instead.
    assert.ok(def.tint.light && def.tint.dark,
      `${id} carries a tint with only one mode — the missing half renders as undefined`)
    for (const bg of LIGHT_CANVAS) {
      const ratio = contrast(def.tint.light, bg)
      assert.ok(ratio >= MIN_RATIO,
        `${id}'s light tint ${def.tint.light} is ${ratio.toFixed(2)}:1 on ${bg} — under ${MIN_RATIO}:1`)
    }
    for (const bg of DARK_CANVAS) {
      const ratio = contrast(def.tint.dark, bg)
      assert.ok(ratio >= MIN_RATIO,
        `${id}'s dark tint ${def.tint.dark} is ${ratio.toFixed(2)}:1 on ${bg} — under ${MIN_RATIO}:1`)
    }
  })

  test(`${id}: a card in the catalog, or a preset the engine serves, actually offers it`, () => {
    // A mark with no consumer is a logo nothing can reach, and the pair are keyed by the SAME
    // string on purpose — the moment they need a mapping table, one of them has drifted. A
    // preset's file is its consumer: Browse draws the mark on its card and the row it saves.
    assert.ok(catalog.CATALOG_BY_ID[id] || existsSync(join(PRESET_DIR, `${id}.py`))
      || existsSync(join(ENGINE_DIR, `${id}.py`)),
      `${id} has a mark but no catalog entry, no preset file and no database engine`)
  })
}
