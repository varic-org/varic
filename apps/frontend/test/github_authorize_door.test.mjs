// THE RETRY THAT CAN END DIFFERENTLY. `abandoned` used to retry through the door that had
// just failed, which for the commonest cause of `abandoned` is a loop with no exit.
//
// WHY THIS SUITE EXISTS — a real report, 2026-09-21. The App was installed on github.com by
// hand while the backend still had no client id, so the one authorization that install was
// going to produce was thrown away. Every later press of Connect opened
// `installations/select_target`, github.com found nothing left to install, rendered the
// installation's SETTINGS page, and never redirected back. The poll timed out into
// `abandoned`, whose primary is "Try again" — which reopened the same dead door. Forever.
//
// The server had the way out the whole time: `oauth/start/` returns `authorize_url` beside
// `url` and `install_url`, documented in `api_workflow_github_oauth.py` as "the repair door
// for a grant that has an installation but no usable token". No frontend file read it. The
// hook offered exactly two doors and both resolved to the install page.
//
// 2026-09-21, the same day, later: the server stopped handing `url` the install page and
// started handing it authorize, so `connect` and `authorize` now open the SAME URL on purpose
// and `abandoned` is a state a first press no longer walks into. The actions stay separate
// because they are separate sentences on separate surfaces.
//
// So these tests pin BEHAVIOUR, not words:
//   - the three doors are distinct hook methods, and `abandoned` retries through authorize
//   - the wizard and the Integrations row agree, because they dead-ended independently
//   - `incomplete` still goes to install — authorize would succeed and land right back
//   - the door map is exhaustive, so a fourth action cannot fall through to `connect`
//
// A REACT-FREE LEAF (the `github_step.test.mjs` pattern): esbuild strips the types, node runs
// the real functions.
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
const outDir = mkdtempSync(join(tmpdir(), 'github-authorize-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const W = await load('../src/pages/ProjectsPage/ProjectModal/githubStatus.ts', 'githubStatus.mjs')
const status = (grant, phase = 'idle', input) => W.githubStepStatus(grant, phase, input)

// A stand-in for the hook. Each door returns its own name, so a test can say WHICH page a
// press would open rather than merely that something was called.
const doors = () => ({
  connect: () => 'connect',
  install: () => 'install',
  authorize: () => 'authorize',
  cancel: () => 'cancel',
  reload: () => 'reload',
})

const opens = (action) => W.GITHUB_DOORS[action](doors())()

// ── the wizard ───────────────────────────────────────────────────────────────────

test('an ABANDONED round trip retries through AUTHORIZE, not the door that just failed', () => {
  const s = status('unset', 'abandoned')
  assert.equal(s.connectAction, 'authorize',
    'abandoned reads as "a closed tab", but its commonest cause is an App that is already '
    + 'installed — and then the install door has nothing to do and returns no code. '
    + 'Retrying it is the loop this exists to break.')
  assert.equal(opens(s.connectAction), 'authorize')
})

test('abandoned stays MUTED — a browser that never came back refused nothing', () => {
  const s = status('unset', 'abandoned')
  assert.equal(s.color, 'fg.muted')
  assert.equal(s.canConnect, true, 'the state must remain actionable, or there is no retry at all')
})

test('INCOMPLETE still goes to install — authorize would land right back here', () => {
  const s = status('incomplete')
  assert.equal(s.connectAction, 'install',
    'incomplete means a token with no installation; authorize re-answers WHO YOU ARE, which '
    + 'is the half that already worked')
  assert.equal(opens(s.connectAction), 'install')
})

// ── the door map ─────────────────────────────────────────────────────────────────

test('every action maps to its own door, and no two share one', () => {
  // THIS MAP IS OVER HOOK METHODS, NOT URLS, and that is why the 2026-09-21 server change did
  // not touch it. `url` and `authorize_url` becoming the same STRING happens one layer down,
  // inside `useGitHubConnect`'s `begin(door)`. Up here the question is only which hook method a
  // rendered button calls, and `connect`/`install`/`authorize` still call three different ones.
  // A rewrite that dropped distinctness on the grounds that "connect and authorize are the same
  // page now" was reading the wrong layer, and it silently stopped asserting `authorize` at all
  // — which is the exact wiring that hid the authorize door from every frontend file for twelve
  // days. Distinctness here IS the live claim.
  const actions = Object.keys(W.GITHUB_DOORS)
  const opened = actions.map(opens)
  assert.deepEqual([...actions].sort(), ['authorize', 'connect', 'install'])
  assert.equal(new Set(opened).size, opened.length,
    'two actions resolving to the same hook method is how `authorize` was unreachable while '
    + 'being returned by the server on every start call')
  // Named one by one, so a rename cannot satisfy distinctness by permuting the map.
  assert.equal(opens('connect'), 'connect')
  assert.equal(opens('install'), 'install')
  assert.equal(opens('authorize'), 'authorize')
  // And the pairing that has broken this flow twice, stated on its own so a failure names it.
  assert.notEqual(opens('connect'), opens('install'),
    'Connect is pointing at the install door again — the dead end, both times')
})

test('the map is exhaustive — an unknown action throws instead of meaning `connect`', () => {
  assert.equal(W.GITHUB_DOORS.nope, undefined,
    'the ternary this replaced sent every unrecognised action to `connect`, which is exactly '
    + 'the door that dead-ends once the App is installed')
})

// ── the two surfaces agree ───────────────────────────────────────────────────────

test('the Integrations row offers Try again on abandoned, and the wizard agrees on the door', () => {
  const C = readFileSync(
    join(here, '../src/pages/DevToolsPage/IntegrationsTab/GitHubSlot.tsx'), 'utf8')
  assert.match(C, /acts\.primary === 'Try again'\) gh\.authorize\(\)/,
    'the row dead-ended independently of the wizard, so it has to be fixed independently — '
    + 'and both were reported by the same user in the same session')
  assert.equal(status('unset', 'abandoned').connectAction, 'authorize')
})
