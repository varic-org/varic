// "Your server" left Settings for a **Models** tab, and Models then left the rail: every AI
// account, My model included, lives in ONE place — Settings › AI providers. Two things have
// to stay true for that not to strand anyone, and neither is visible in a screenshot.
//
//   1. `?tab=models` and `?tab=settings&section=server` REDIRECT to My model there
//      (`open=endpoint`), a project's to its own Settings › AI. A deleted redirect does not 404
//      and does not warn: it opens a plausible wrong pane.
//   2. `models` is in no rail and no CAPABILITIES list — two places for one account is the
//      confusion this removed.
//
// EVALUATED, NOT MATCHED, for the redirect: the real function is lifted out of navigation.ts
// and RUN, so this fails if it is deleted, stops firing, or starts pointing somewhere that
// has no server on it. Lifted rather than imported because navigation.ts pulls react +
// react-router-dom (same technique as legacy_credentials_redirect.test.mjs).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')

const NAV = readFileSync(join(here, '../src/pages/DevToolsPage/navigation.ts'), 'utf8')
const TABS = readFileSync(join(here, '../src/pages/DevToolsPage/tabs.ts'), 'utf8')
const OPTIONS = readFileSync(join(here, '../src/pages/DevToolsPage/SettingsTab/options.ts'), 'utf8')

/** The whole declaration of `function <name>`, type-stripped. */
const functionNamed = (src, name) => {
  const at = src.indexOf(`function ${name}`)
  assert.notEqual(at, -1, `navigation.ts no longer declares ${name} — the legacy `
    + '?section=server deep link now falls through to the default pane in silence')
  let i = src.indexOf('{', at)
  let depth = 0
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++
    else if (src[i] === '}' && --depth === 0) break
  }
  return transformSync(src.slice(at, i + 1), { loader: 'ts' }).code
}

const MY_MODEL = NAV.match(/const MY_MODEL = (\{[^}]*\})/)
assert.ok(MY_MODEL, 'navigation.ts no longer names where My model lives')
const modelsTabRedirect = new Function(
  `const MY_MODEL = ${MY_MODEL[1]}; ${functionNamed(NAV, 'modelsTabRedirect')}; return modelsTabRedirect`,
)()

const redirect = (qs) => {
  const out = modelsTabRedirect(new URLSearchParams(qs))
  return out === null ? null : Object.fromEntries(out)
}

test('the Models tab and the retired Settings section both land on My model in AI providers', () => {
  for (const old of ['tab=models', 'tab=settings&section=server']) {
    assert.deepEqual(redirect(old), { tab: 'settings', section: 'providers', open: 'endpoint' }, old)
  }
})

test('a project address keeps its project: its own Settings › AI, on My model', () => {
  assert.deepEqual(redirect('project_id=42&tab=models'), { project_id: '42', tab: 'settings', section: 'providers', open: 'endpoint' })
  const next = redirect('tab=settings&section=server&project_id=42&stream=general')
  assert.equal(next.project_id, '42')
  assert.equal(next.stream, 'general')
})

test('it fires ONLY for the retired addresses, so every other navigation is untouched', () => {
  // The effect that calls this runs on every navigation in the app.
  assert.equal(redirect('tab=settings&section=environment'), null)
  assert.equal(redirect('tab=settings'), null)
  assert.equal(redirect('tab=settings&section=providers&open=endpoint'), null)
  assert.equal(redirect('tab=integrations&section=server'), null)
  assert.equal(redirect(''), null)
})

test('the effect still consumes it, and asking for Models by name goes straight there', () => {
  // The lift proves the FUNCTION is correct; it cannot see whether anything calls it. A
  // redirect nobody invokes is identical, from the user's side, to a deleted one.
  assert.match(NAV, /modelsTabRedirect\(searchParams\)/, 'modelsTabRedirect is no longer applied by the navigation effect')
  // Where asking for it by name LANDS is behaviour: test/connect_review.test.mjs (a project on
  // the workspace's AI opens the workspace's My model).
  assert.match(NAV, /n\.delete\('open'\)/, 'a consumed open= must not follow the user to the next tab')
})

// ── The id params, EVALUATED ────────────────────────────────────────────────────
// `idParam` is lifted and run the same way. It is the rule `run` always had and
// `project_id` never did, and the Models tab is what made that difference reachable: it is
// the one capability pane that fetches UNCONDITIONALLY on mount.

const idParam = new Function(`${functionNamed(NAV, 'idParam')}; return idParam`)()

test('a malformed project_id is ABSENT, not NaN', () => {
  // `?project_id=abc&tab=models`. parseInt gave NaN; `projectId === null` is false, so the
  // bounce to the projects list never fired and `?? 0` did not catch it either — the pane
  // issued GET …/projects/NaN/endpoint/, took a 422, and parked on load_error for good.
  assert.equal(idParam('abc'), null)
  assert.equal(idParam('12abc'), null)
  assert.equal(idParam(''), null)
  assert.equal(idParam(null), null)
})

test('project 0 is not a project', () => {
  // No row in either plane has id 0. `?project_id=0` and the shell's old `?? 0` fallback
  // spelled the same request for nowhere.
  assert.equal(idParam('0'), null)
  assert.equal(idParam('-1'), null)
})

test('a real id survives, including the cloud range', () => {
  // The lane predicates read this number directly — `isCloudProject(NaN)` answers `false`,
  // i.e. a malformed id would have classified as LOCAL to every credential lane on the page.
  assert.equal(idParam('42'), 42)
  assert.equal(idParam('999999'), 999999)
  assert.equal(idParam('1000042'), 1000042)
})

test('both id params go through it — the rule is not re-derived per param', () => {
  assert.match(NAV, /const projectId = idParam\(searchParams\.get\('project_id'\)\)/)
  assert.match(NAV, /const runParam = idParam\(searchParams\.get\('run'\)\)/)
})

// ── The tab itself ───────────────────────────────────────────────────────────────
// Lifted the same way: `CAPABILITIES` and `RAIL_FOOTER` are plain arrays, so they are
// evaluated rather than regex-matched.

const arrayNamed = (src, name) => {
  const at = src.indexOf(`const ${name}`)
  assert.notEqual(at, -1, `tabs.ts no longer declares ${name}`)
  // `= [`, not the first `[` — these are annotated `: Tab[] = [...]`, and the annotation's
  // empty brackets would parse as an empty array that passes nothing and fails everything.
  const open = src.indexOf('[', src.indexOf('=', at))
  const close = src.indexOf(']', open)
  return JSON.parse(src.slice(open, close + 1).replace(/'/g, '"'))
}

const CAPABILITIES = arrayNamed(TABS, 'CAPABILITIES')
const RAIL_FOOTER = arrayNamed(TABS, 'RAIL_FOOTER')

test('Models is no capability and no rail item: one place for every AI account', () => {
  assert.ok(!CAPABILITIES.includes('models'), 'a Models tab is back beside Settings › AI providers')
  assert.ok(!RAIL_FOOTER.includes('models'))
  assert.deepEqual(CAPABILITIES.filter(t => RAIL_FOOTER.includes(t)), ['runner', 'team', 'settings'])
  assert.match(TABS, /TAB_LABELS[\s\S]*models: 'Models'/, '`models` keeps its label so the address still types')
})

test('Settings no longer owns a "server" section', () => {
  // Two live routes to one screen is how the previous placement survived a redesign that
  // was supposed to replace it.
  const sections = arrayNamed(OPTIONS, 'SECTIONS')
  assert.ok(!sections.includes('server'),
    'SECTIONS still lists `server` — the pane was moved to its own tab, not copied')
})

const claudeAccountRedirect = new Function(
  `${functionNamed(NAV, 'claudeAccountRedirect')}; return claudeAccountRedirect`,
)()

test('an old Claude link in Integrations lands on Settings → AI providers', () => {
  const next = Object.fromEntries(claudeAccountRedirect(new URLSearchParams('tab=integrations&section=claude&project_id=4')))
  assert.deepEqual(next, { tab: 'settings', section: 'providers', project_id: '4' })
  assert.equal(claudeAccountRedirect(new URLSearchParams('tab=integrations&section=github')), null)
  assert.match(NAV, /claudeAccountRedirect\(searchParams\)/)
})
