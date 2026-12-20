// The Projects tab never flashes empty while its list loads (R699): skeleton on the first read,
// cards or the empty state once it settles, an error never a skeleton. Source assertions —
// this app has no component test runner.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')

const PAGE = read('../src/pages/ProjectsPage.tsx')
const CARD = read('../src/pages/ProjectsPage/SkeletonCard.tsx')
const UI_SKELETON = read('../../../packages/ui/src/components/Skeleton.tsx')

// ── the wiring ─────────────────────────────────────────────────────────────────

test('the page draws every list state from the one read', () => {
  assert.match(PAGE, /\{loading && !error && \(\s*<Grid role="status" aria-busy="true" aria-label="Loading projects"/,
    'the skeleton grid is not a busy status region')
  assert.match(PAGE, /\{!loading && !error && projects\.length === 0 && \(\s*<EmptyState/)
  assert.match(PAGE, /\{!loading && !error && projects\.length > 0 && \(/)
})

test('a refetch after create, delete or rename keeps the cards on screen', () => {
  const fetchBody = PAGE.slice(PAGE.indexOf('const fetchProjects = useCallback('), PAGE.indexOf('}, [])', PAGE.indexOf('const fetchProjects')))
  assert.ok(!fetchBody.includes('setLoading(true)'),
    '`fetchProjects` resets `loading`, so every refetch blanks the list into the skeleton')
  assert.match(PAGE, /const \[loading, setLoading\] = useState\(true\)/, '`loading` must still start true for the first read')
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

test('one primary New project: the header has it only beside cards, the empty state otherwise', () => {
  assert.match(PAGE, /\{projects\.length > 0 && <Button onClick=\{handleOpenCreateModal\}>\+ New project<\/Button>\}/)
  assert.doesNotMatch(PAGE, /New Project/)
})

test('a long folder path ellipses inside the card: its column may shrink, the full path is the title', () => {
  const card = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(card, /<Box flex="1" minW="0">/, 'without minW=0 the flex column grows to the path and pushes the menu out')
  assert.match(card, /<FolderLine path=\{project\.folder\} \/>/)
  assert.match(card, /minW="0" title=\{path\}/, 'the full path is the title')
})
