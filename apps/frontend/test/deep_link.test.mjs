// The extension's `Connect` button opens /devtools?tab=settings&section=siteorigins with
// NO project_id — an origin that has no project has no id to put there. The app has to
// carry that request through the project pick, and must NOT carry it anywhere else.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see trace.test.mjs):
// esbuild strips the types and node's built-in runner executes. Both modules under test
// are leaves — no react, no service layer — precisely so this is testable at all.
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
const out = mkdtempSync(join(tmpdir(), 'deep-link-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { projectsRedirectUrl, openProjectUrl, projectsListWithoutTwin, hasTwinAsk } =
  await load('../src/utils/deepLink.ts', 'deepLink.mjs')
const { resolveSection, navLists } =
  await load('../src/pages/DevToolsPage/SettingsTab/options.ts', 'options.mjs')

// ─── the deep link survives the project pick ────────────────────────────────────

test('a tab+section ask with no project_id is carried to the projects list', () => {
  assert.equal(
    projectsRedirectUrl('?tab=settings&section=siteorigins'),
    '/devtools/projects?tab=settings&section=siteorigins',
  )
})

test('picking a project from that list resumes the asked-for tab and section', () => {
  const list = projectsRedirectUrl('?tab=settings&section=siteorigins')
  const search = list.slice(list.indexOf('?'))
  assert.equal(
    openProjectUrl(1, search),
    '/devtools?project_id=1&tab=settings&section=siteorigins',
  )
})

test('a tab with no section is carried on its own', () => {
  assert.equal(projectsRedirectUrl('?tab=workflows'), '/devtools/projects?tab=workflows')
  assert.equal(openProjectUrl(7, '?tab=workflows'), '/devtools?project_id=7&tab=workflows')
})

// ─── and does not leak into ordinary navigation ─────────────────────────────────

test('a plain visit to /devtools redirects to the bare projects list', () => {
  assert.equal(projectsRedirectUrl(''), '/devtools/projects')
  assert.equal(projectsRedirectUrl('?project_id=1'), '/devtools/projects')
})

test('picking a project the ordinary way opens it with NO remembered section', () => {
  // The sidebar switcher and every card click on a list nobody was redirected to.
  assert.equal(openProjectUrl(1, ''), '/devtools?project_id=1')
  assert.equal(openProjectUrl(1, '?slack=connected'), '/devtools?project_id=1')
})

test('a lone section is not a destination — the tab is what is being asked for', () => {
  assert.equal(projectsRedirectUrl('?section=siteorigins'), '/devtools/projects')
  assert.equal(openProjectUrl(1, '?section=siteorigins'), '/devtools?project_id=1')
})

test('nothing but tab, section, origin and a twin\'s run rides along', () => {
  assert.equal(
    openProjectUrl(1, '?tab=settings&section=environment&stream=general&run=9&conv=abc'),
    '/devtools?project_id=1&tab=settings&section=environment',
  )
})

// ─── the extension's origin rides with the ask, as a prefill only ───────────────

test('an origin is carried through the project pick, encoded exactly once', () => {
  const asked = '?tab=settings&section=siteorigins&origin=https%3A%2F%2Fa.b'
  const list = projectsRedirectUrl(asked)
  assert.equal(list, '/devtools/projects?tab=settings&section=siteorigins&origin=https%3A%2F%2Fa.b')
  const opened = openProjectUrl(3, list.slice(list.indexOf('?')))
  assert.equal(opened, '/devtools?project_id=3&tab=settings&section=siteorigins&origin=https%3A%2F%2Fa.b')
  // What the pane's useSearchParams().get('origin') will read: the site, not %2F soup.
  assert.equal(new URLSearchParams(opened.slice(opened.indexOf('?'))).get('origin'), 'https://a.b')
})

test('an origin with no tab is not an ask for anything and is dropped', () => {
  assert.equal(projectsRedirectUrl('?origin=https%3A%2F%2Fa.b'), '/devtools/projects')
  assert.equal(openProjectUrl(3, '?origin=https%3A%2F%2Fa.b'), '/devtools?project_id=3')
  assert.equal(openProjectUrl(3, '?section=siteorigins&origin=https%3A%2F%2Fa.b'), '/devtools?project_id=3')
})

// ─── a `twin` ask carries its run to the projects list, which says so and drops both ───

test('a twin ask carries its run to the projects list', () => {
  // Emitted in CARRIED order, not the link's.
  assert.equal(
    projectsRedirectUrl('?tab=workflows&run=42&twin=33'),
    '/devtools/projects?tab=workflows&twin=33&run=42',
  )
})

test('a run with no twin is still dropped — it names a run in a project nobody picked', () => {
  assert.equal(projectsRedirectUrl('?tab=workflows&run=42'), '/devtools/projects?tab=workflows')
  assert.equal(openProjectUrl(3, '?tab=workflows&run=42'), '/devtools?project_id=3&tab=workflows')
})

test('a hand-picked project never inherits the twin or its cloud run from the list', () => {
  // The list carries both only to say so; a card click is a different project by
  // definition, and DevToolsPage does read `run` — so the pick drops them and keeps the rest.
  assert.equal(
    openProjectUrl(3, '?tab=workflows&run=42&twin=33'),
    '/devtools?project_id=3&tab=workflows',
  )
  assert.equal(
    openProjectUrl(3, '?tab=settings&section=siteorigins&twin=33&run=42'),
    '/devtools?project_id=3&tab=settings&section=siteorigins',
  )
})

test('the list url after the notice keeps the ask minus the twin and its run', () => {
  assert.equal(
    projectsListWithoutTwin('?tab=workflows&run=42&twin=33'),
    '/devtools/projects?tab=workflows',
  )
  assert.equal(projectsListWithoutTwin('?twin=33&run=42'), '/devtools/projects')
})

test('a twin with no tab is not an ask for anything and is dropped, run with it', () => {
  assert.equal(projectsRedirectUrl('?twin=33&run=42'), '/devtools/projects')
  assert.equal(openProjectUrl(3, '?twin=33&run=42'), '/devtools?project_id=3')
})

// ─── the section the link asked for is resolved honestly ────────────────────────

test('a garbage section falls back to the default pane', () => {
  assert.equal(resolveSection('nonsense'), 'box')
  assert.equal(resolveSection(undefined), 'box')
  assert.equal(resolveSection('__proto__'), 'box')
  // The Harness is the WORKSPACE's now: a project never resolves it.
  assert.equal(resolveSection('intelligence'), 'box')
})

test('the section a deep link asked for is KEPT, not silently swapped', () => {
  // The whole point: someone was sent here by a button that promised a destination.
  // The pane answers honestly — since the extension bridge (2026-08-29), a local
  // project's siteorigins pane is ExtensionBridgeSection rather than a cloud-only
  // notice, so it is not cloud-gated.
  assert.equal(resolveSection('siteorigins'), 'siteorigins')
  const ctx = { hasDeployment: false, onBox: false }
  assert.equal(navLists('siteorigins', ctx), true)
  assert.equal(navLists('environment', ctx), true)
})

test('every project lists Box: a local one\u2019s box is this computer', () => {
  assert.equal(resolveSection('box'), 'box')
  assert.equal(navLists('box', { hasDeployment: false, onBox: false, appRunner: true }), true)
  assert.equal(navLists('box', { hasDeployment: true, onBox: true }), true)
})

test('a box project never lists the machine token: its token is the box\u2019s own', () => {
  // Real box e2e: Settings showed a box project's token and a start command for it.
  const ctx = { isLocal: false, hasDeployment: true }
  assert.equal(navLists('runner', { ...ctx, onBox: true }), false)
  // Not before the project has said where it runs either: no flash of the token.
  assert.equal(navLists('runner', { ...ctx, onBox: null }), false)
  assert.equal(navLists('runner', { ...ctx, onBox: false }), true)
  assert.equal(navLists('runner', { isLocal: true, hasDeployment: false, onBox: false }), true)
  // The app starts that project's runner itself: a token and a start command there invite a second.
  assert.equal(navLists('runner', { isLocal: true, hasDeployment: false, onBox: false, appRunner: true }), false)
  assert.equal(navLists('box', { ...ctx, onBox: true }), true)
  assert.equal(navLists('workers', { ...ctx, hasDeployment: false, onBox: true }), false)
})

test('All boxes is the deployment-wide staff view: listed only when the deployment lets you read it', () => {
  // Real box e2e #2: a workspace OWNER was told "Only an admin can see every box" — they are
  // an admin, of their workspace. The fleet is varic staff's, so a non-staff user never sees it.
  const ctx = { isLocal: false, hasDeployment: true, onBox: true }
  assert.equal(navLists('workers', { ...ctx, fleet: false }), false)
  assert.equal(navLists('workers', { ...ctx, fleet: true }), true)
  assert.equal(navLists('workers', { ...ctx, hasDeployment: false, fleet: true }), false)
})

test('hasTwinAsk: a positive-int twin beside a tab, and nothing else', () => {
  assert.equal(hasTwinAsk('?twin=33&tab=workflows&run=42'), true)
  assert.equal(hasTwinAsk('?twin=33&tab=integrations&section=github'), true)
  assert.equal(hasTwinAsk('?twin=33'), false, 'no destination, no ask')
  assert.equal(hasTwinAsk('?tab=workflows'), false)
  for (const bad of ['0', '-1', 'abc', '03', '1.5', '']) {
    assert.equal(hasTwinAsk(`?twin=${bad}&tab=workflows`), false, bad)
  }
})
