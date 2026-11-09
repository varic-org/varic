// The Projects tab never flashes empty while the hosted list loads (R699).
//
// `listPending` (utils/cloudProjects.ts) is the one gate the page draws its loading state
// from: skeleton while nothing real can be drawn and a source is still answering; cards
// always win over skeletons; a settled empty answer wins over nothing; an error is never a
// skeleton. The leaf is import-free and is EXECUTED here. The wiring claims are source
// assertions — this app has no component test runner.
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
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'projects-skeleton-test-')), 'cloudProjects.mjs')
writeFileSync(file, transformSync(read('../src/utils/cloudProjects.ts'), { loader: 'ts', format: 'esm' }).code)
const { listPending } = await import(file)

const PAGE = read('../src/pages/ProjectsPage.tsx')
const CARD = read('../src/pages/ProjectsPage/SkeletonCard.tsx')
const UI_SKELETON = read('../../../packages/ui/src/components/Skeleton.tsx')

const loading = { kind: 'loading' }
const settled = [{ kind: 'none' }, { kind: 'unreachable', text: 'x' }, { kind: 'ready', projects: [] }]

// ── the gate ───────────────────────────────────────────────────────────────────

test('skeleton while the local list is on its first read, whatever the cloud says', () => {
  for (const cloud of [loading, ...settled]) {
    assert.equal(listPending(true, cloud, 0, null), true, cloud.kind)
    assert.equal(listPending(true, cloud, 3, null), true, `${cloud.kind}: a stale count never pre-empts the first read`)
  }
})

test('local settled, cloud still answering, nothing drawable: skeleton, not "No projects yet"', () => {
  assert.equal(listPending(false, loading, 0, null), true)
})

test('cards always win over skeletons: hosted cards append to local ones', () => {
  assert.equal(listPending(false, loading, 1, null), false)
})

test('a settled empty answer from both sources is the empty state, not a skeleton', () => {
  for (const cloud of settled) assert.equal(listPending(false, cloud, 0, null), false, cloud.kind)
})

test('an error is never a skeleton', () => {
  assert.equal(listPending(true, loading, 0, 'Failed to load projects'), false)
  assert.equal(listPending(false, loading, 0, 'Failed to load projects'), false)
})

test('web without the desktop bridge collapses to `loading` alone', () => {
  // useCloudProjects starts at `none` when there is no bridge, so the gate is the local read.
  assert.match(read('../src/pages/ProjectsPage/useCloudProjects.ts'),
    /bridge\?\.cloudProjects \? \{ kind: 'loading' \} : \{ kind: 'none' \}/)
  assert.equal(listPending(true, { kind: 'none' }, 0, null), true)
  assert.equal(listPending(false, { kind: 'none' }, 0, null), false)
})

// ── the wiring ─────────────────────────────────────────────────────────────────

test('the page draws every list state from the one gate', () => {
  assert.match(PAGE, /const pending = listPending\(loading, cloud, cards\.length, error\)/)
  assert.match(PAGE, /\{pending && \(\s*<Grid role="status" aria-busy="true" aria-label="Loading projects"/,
    'the skeleton grid is not a busy status region')
  assert.match(PAGE, /\{!cloudCreate && !pending && !error && cards\.length === 0 && \(\s*<EmptyState/)
  assert.match(PAGE, /\{!pending && !error && cards\.length > 0 && \(/)
  assert.match(PAGE, /\{!pending && \(\s*<CloudListRow/)
  const jsx = PAGE.slice(PAGE.indexOf('return (\n    <Frame>'))
  assert.ok(!/\{!?loading &&/.test(jsx), 'a list state is still gated on the local read alone')
})

test('a refetch after create, delete or rename keeps the cards on screen', () => {
  const fetchBody = PAGE.slice(PAGE.indexOf('const fetchProjects = useCallback('), PAGE.indexOf('}, [])', PAGE.indexOf('const fetchProjects')))
  assert.ok(!fetchBody.includes('setLoading(true)'),
    '`fetchProjects` resets `loading`, so every refetch blanks the list into the skeleton')
  assert.match(PAGE, /useState\(!cloudCreate\)/, '`loading` must still start true for the first read')
  assert.match(fetchBody, /setLoading\(false\)/, 'the first read must still settle `loading`')
})

test('three cards, varied, mirroring ProjectCard — not a stamped row', () => {
  assert.match(PAGE, /\[0, 1, 2\]\.map\(i => <SkeletonCard key=\{i\} index=\{i\} \/>\)/)
  assert.ok(!PAGE.includes('Array.from({ length: 6 })'))
  assert.match(CARD, /TITLE_WIDTHS\[index % 3\]/)
  assert.match(CARD, /<Box aria-hidden /, 'the cards must be hidden from the tree; the grid announces')
})

test('SkeletonCard is built from @varic/ui and semantic tokens only', () => {
  assert.match(CARD, /import \{ Box, Flex, Skeleton \} from '@varic\/ui'/)
  assert.ok(!/design-system/.test(CARD), 'the card still reaches into the shrinking design-system shim')
  assert.ok(!/\bcolors\b/.test(CARD), 'the card still reads the `colors` shim')
  assert.ok(!/<style>/.test(CARD), 'inline keyframes — the Skeleton primitive already pulses')
  assert.ok(!/style=\{\{/.test(CARD), 'an inline style object instead of token props')
  assert.ok(!/#[0-9a-fA-F]{3,6}\b/.test(CARD), 'a raw hex colour')
})

test('@varic/ui Skeleton holds still under prefers-reduced-motion', () => {
  assert.match(UI_SKELETON, /'@media \(prefers-reduced-motion: reduce\)': \{ animation: 'none' \}/)
})
