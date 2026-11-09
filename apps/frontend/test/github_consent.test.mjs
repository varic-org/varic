// HOW the consent URL is opened, and the two things that must never happen again.
//
//   1. THE WEB APP MUST NOT NAVIGATE AWAY. `window.location.href = url` destroyed the create
//      wizard: the callback returns to /devtools/projects, `modalOpen` is plain `useState`, and
//      nothing reopens it — so "click Connect GitHub while creating a project", the flow this
//      whole feature exists for, came back to a closed modal and an empty form. A popup keeps
//      the modal mounted, which is what the poll needs anyway.
//   2. A BLOCKED POPUP MUST SAY SO. `window.open` returning null is silent; a button that
//      appears to do nothing is worse than one that refuses.
//
// The decision is a react-free leaf so it can be executed here rather than described: the two
// planes disagree only about which opener exists, and that fork is the whole of it. What is left
// in the hook (an interval, a deadline, an effect) is asserted on the SOURCE below — this repo
// has no component test runner, and `projects_page_warning.test.mjs` set that precedent.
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
const outDir = mkdtempSync(join(tmpdir(), 'github-consent-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(read(rel), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const C = await load('../src/hooks/githubConsent.ts', 'githubConsent.mjs')
const HOOK = read('../src/hooks/useGitHubConnect.ts')
const PAGE = read('../src/pages/ProjectsPage.tsx')

/** A fake host: records the calls, and answers `open` with whatever the case needs. */
const host = (opened, over = {}) => {
  const calls = { external: [], open: [] }
  return [{
    open: (url, target, features) => { calls.open.push({ url, target, features }); return opened },
    ...over,
  }, calls]
}

// ── the fork between the two planes ───────────────────────────────────────────────

test('desktop hands the URL to the SYSTEM browser and opens no window of its own', () => {
  const external = []
  const [h, calls] = host(null, { openExternal: (url) => external.push(url) })
  assert.equal(C.openConsent('https://github.com/apps/x/installations/new', h), 'external')
  assert.deepEqual(external, ['https://github.com/apps/x/installations/new'])
  assert.deepEqual(calls.open, [], 'the packaged app opened a browser window inside itself')
})

test('web opens a POPUP, so the surface that started the flow stays mounted', () => {
  const [h, calls] = host({ closed: false })
  assert.equal(C.openConsent('https://github.com/apps/x', h), 'popup')
  assert.equal(calls.open.length, 1)
  const [call] = calls.open
  assert.equal(call.url, 'https://github.com/apps/x')
  // A NAMED target, so pressing Connect twice reuses one window instead of stacking two
  // consent screens the user then has to reconcile.
  assert.ok(call.target && call.target !== '_blank', 'the consent window has no reusable name')
  assert.match(call.features, /popup/, 'no features string — this opens a full tab, not a popup')
})

test('a blocked popup is reported, never swallowed', () => {
  const [h] = host(null)
  assert.equal(C.openConsent('https://github.com/apps/x', h), 'blocked')
  // And the sentence it produces has to name both ways forward: pop-ups, or the paste lane
  // that is a peer of Connect on every surface.
  assert.match(C.POPUP_BLOCKED, /pop-?up/i)
  assert.match(C.POPUP_BLOCKED, /token/i)
})

// ── the third host: the hosted page INSIDE the desktop app ─────────────────────────

test("inside the app's cloud view a refused window is the system browser, not a blocker", () => {
  // The cloud view has no bridge (`window.varic` is absent), so it takes the `open` road — and
  // the shell refuses the child window and hands the URL to the system browser, which reads
  // here as `null`. That is the consent screen OPENING. Reported as `blocked` it would print
  // "your browser blocked the GitHub window" over a GitHub tab that is right there, and never
  // start the poll that is waiting for it.
  const [h, calls] = host(null, { cloudWindow: true })
  assert.equal(C.openConsent('https://github.com/login/oauth/authorize', h), 'external')
  assert.equal(calls.open.length, 1, 'the cloud view never asked the shell to open anything')
})

test('an older app that still opens the window is a popup', () => {
  // No capability flag separates the two shells, and none is needed: the shell that still
  // opens a child window answers with one, and the answer is the whole of the question.
  const [h] = host({ closed: false }, { cloudWindow: true })
  assert.equal(C.openConsent('https://github.com/login/oauth/authorize', h), 'popup')
})

// ── what the hook must still be doing (source, not render) ────────────────────────

test('the hook never assigns window.location — that is the defect, spelled out', () => {
  assert.doesNotMatch(HOOK, /location\.href\s*=/,
    'Connect GitHub navigates the whole app away again, and the create wizard dies with it')
  assert.match(HOOK, /openConsent\(/, 'the hook stopped going through the tested opener')
})

test('the poll STOPS when the surface that started it is switched off', () => {
  // `enabled` going false has to halt the interval, not merely skip the next first read: the
  // create modal stays MOUNTED by design, so closing it used to leave a 3s poll running for
  // three minutes — each tick a real installation-repositories walk of up to ten pages, which
  // is the exact third-party rate-limit spend `enabled` exists to prevent.
  const guard = HOOK.match(/if \(!enabled\)[^\n]*\n?[^\n]*/)
  assert.ok(guard, 'the !enabled branch is gone')
  assert.match(guard[0], /stop\(\)/,
    'a disabled surface leaves its poll running against a third party')
})

test('the abandoned/connecting phase does not outlive the switch-off either', () => {
  // A row left saying "Waiting for GitHub in your browser…" with nothing watching for it is
  // the same lie as a pending grant drawn as connected.
  assert.match(HOOK, /if \(!enabled\)[\s\S]{0,200}setPhase\('idle'\)/,
    'a switched-off surface keeps claiming a round trip is in flight')
})

test('the DEADLINE read settles like any other tick, so the row it feeds reloads too', () => {
  // TWO EXITS FROM THE POLL, and for one day only one of them reported. The ordinary tick
  // calls `onSettled`, which is how `GitHubSlot.tsx` reloads the PROJECT's connections — a
  // different record from the grant this hook holds. The deadline read (added when the server
  // learned to chain a first connect on to the install page, so a grant can land while the
  // second leg is still open) read the grant, set the phase and told nobody. A connection that
  // arrives in the last few seconds of the three minutes then updates this hook and leaves the
  // row's connection list stale until someone reloads the page by hand.
  //
  // Asserted on the branch rather than on a count, so moving the call out of the deadline
  // block cannot be satisfied by the tick's own one.
  const i = HOOK.indexOf('now > deadline')
  assert.ok(i > 0, 'the deadline branch is gone — the poll now runs forever or ends elsewhere')
  const branch = HOOK.slice(i, HOOK.indexOf('.catch(() => setPhase(', i))
  assert.match(branch, /settled\.current\?\.\(/,
    'the deadline read updates this hook and never tells the surface, so the connections list '
    + 'behind the row stays stale for a grant that landed seconds before the cutoff')
  assert.match(branch, /d\.status !== 'unset'/,
    'an `unset` deadline read is the one that really did not come back — settling on it would '
    + 'report a grant that is not there')
})

// ── the wizard's link must not fail silently ──────────────────────────────────────

test('a failed link-repo is reported on the created project, never swallowed', () => {
  // `linkRepo(...).catch(() => {})` plus a wizard drawing `incomplete` as Connected is how a
  // project ended up with `github_repo` set and no credential row at all, silently.
  assert.doesNotMatch(PAGE, /linkRepo\([^)]*\)\s*\.catch\(\(\)\s*=>\s*\{\s*\}\)/,
    'the wizard is swallowing a failed link-repo again')
  assert.match(PAGE, /linkRepo\([\s\S]{0,800}?credentialCaveatState/,
    'the link failure no longer rides the navigation into the project it belongs to')
})

test('a consent popup closes itself instead of leaving a second app window open', () => {
  assert.match(PAGE, /window\.opener[\s\S]{0,300}?window\.close\(\)/,
    'the popup lands on the projects page and stays there, beside the wizard it came from')
})

// ── two doors, and the hook must keep them apart ──────────────────────────────────

test('the hook opens whichever door it was asked for, and Connect asks for AUTHORIZE', () => {
  // The dead end that started this: `Connect GitHub` opened the App INSTALL page, which for
  // anyone who already has the App installed renders a `Configure` link and ends the flow —
  // no code, no callback, no error. Authorize completes either way. `install_url` is the same
  // response's second field and belongs to `incomplete`, never to Connect.
  //
  // THE TITLE IS TRUE AGAIN, and the assertion never moved. For twelve days this test's name
  // promised the fix while its body pinned the bug, because `url` was the install page —
  // anyone skimming test names read "already fixed". 2026-09-21: the SERVER made the title
  // true. `oauth/start/` returns the authorize URL as `url`, so `begin('url')` IS asking for
  // authorize, and the door name stays `url` because three deploys (cloud, web, desktop OTA)
  // ship separately and every installed desktop app reads that key until it takes a bundle.
  assert.match(HOOK, /begin\('url'\)/, 'connect() no longer opens the authorize door')
  assert.match(HOOK, /begin\('install_url'\)/, 'the way out of incomplete is gone')
  // Both go through the ONE opener that is actually tested above, and through the one poll —
  // a second copy of either is a second place for "the browser never came back" to be wrong.
  assert.equal((HOOK.match(/openConsent\(/g) || []).length, 1,
    'a second consent opener appeared beside the tested one')
  assert.equal((HOOK.match(/setInterval\(/g) || []).length, 1,
    'the install door grew its own poll instead of reusing the one that is tested')
})
