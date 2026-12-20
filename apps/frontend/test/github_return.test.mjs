// Connect GitHub from the hosted pages INSIDE the desktop app: the way back.
//
// That page sends GitHub to the SYSTEM browser, which shares no cookie with the app and is
// often signed in to nothing. The callback completes only for the exact user who started the
// flow, so an anonymous arrival is sent to `/github/finish` — behind the session gate — to sign
// in and take the SAME callback again; a failure is read on `/github/return`, outside every
// gate, because the projects page folds into `/get-varic` in a browser that is not the app.
//
// The leaf (`utils/githubReturn.ts`) and the service's URL builder are EXECUTED. What lives in
// a route table, a hook or a page is asserted on the source — this repo has no component test
// runner (`github_consent.test.mjs` is the precedent).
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
const outDir = mkdtempSync(join(tmpdir(), 'github-return-test-'))

async function load(rel, name, edit = (s) => s) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(edit(read(rel)), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const R = await load('../src/utils/githubReturn.ts', 'githubReturn.mjs')
const { safeNext } = await load('../src/utils/signupHref.ts', 'signupHref.mjs')
// The real service over a stand-in for `./axios` — only its base is read here. The API is NOT
// always on the page's origin (dev: :5173 and :8000), which is the reason the builder asks.
const { githubService, appFinishesGitHub } = await load('../src/services/githubService.ts', 'githubService.mjs', (s) => s
  .replace("import api from './axios'", "const api = { defaults: { baseURL: 'https://api.example' } }")
  .replace(/^export \* from '\.\/githubTypes'$/m, '')
  .replace(/^import type \{[\s\S]*?\} from '\.\/githubTypes'$/m, ''))

const SERVICE = read('../src/services/githubService.ts')
const APP = read('../src/App.tsx')
const HOOK = read('../src/hooks/useGitHubConnect.ts')
const OPEN = read('../src/pages/OpenInAppPage.tsx')
const FINISH = read('../src/pages/GitHubFinishPage.tsx')
const RETURN = read('../src/pages/GitHubReturnPage.tsx')
const LOGIN = read('../src/pages/LoginPage.tsx')
const PROJECTS = read('../src/pages/ProjectsPage.tsx')

// A state in the shape Django's signer mints: base64url, `:`-separated, and a leading `.` when
// the payload was compressed. The characters are the point of the cases that carry it.
const STATE = '.eJyrVkrOz0lVslIyVNJRKijKz0otSc5ILQIKmSvVAgCWtAkz:1tXyZ0:Ab-C_dEfGh1jKlMn0pQrStUvWx'
const O = 'https://uat.varic.example'

// ── the leaf: what may ride the resume ─────────────────────────────────────────────

test('the resume carries the four keys GitHub sends and nothing else', () => {
  const q = R.resumeQuery(`?code=abc&installation_id=77&setup_action=install&state=${encodeURIComponent(STATE)}`
    + '&resumed=0&next=//evil.example&error=x')
  assert.deepEqual(Object.fromEntries(new URLSearchParams(q)), {
    code: 'abc', state: STATE, installation_id: '77', setup_action: 'install',
  })
})

test('no state is nothing to resume', () => {
  // The state is the only thing the callback trusts; without it the round trip would end at
  // `missing_state` anyway, one full-page navigation later.
  assert.equal(R.resumeQuery('?code=abc'), null)
  assert.equal(R.resumeQuery('?state='), null)
  assert.equal(R.resumeQuery(''), null)
})

test('a code is NOT required — the org-request leg has none', () => {
  // `setup_action=request` arrives with a state and no code: GitHub minted nothing, an admin
  // has to approve. Requiring a code here would strand exactly that person on an error.
  const q = R.resumeQuery(`?setup_action=request&state=${encodeURIComponent(STATE)}`)
  assert.deepEqual(Object.fromEntries(new URLSearchParams(q)), { state: STATE, setup_action: 'request' })
})

test('every refusal the callback can name has a sentence, and the desktop one says what to do', () => {
  for (const reason of ['github_denied', 'expired_state', 'not_the_initiator', 'exchange_failed',
    'missing_code', 'missing_state', 'bad_state']) {
    assert.ok(R.GITHUB_REASONS[reason], `${reason} has no sentence on the web page`)
    assert.ok(R.githubReturnSentence(reason), `${reason} has no sentence on the return page`)
  }
  // The web sentence says "sign in as the account you started from" — in a browser that is
  // signed in as somebody ELSE, with no Connect button on the page, that is not an instruction.
  // It is also what a browser that never signed in is told, so it must be true of both.
  assert.match(R.githubReturnSentence('not_the_initiator'), /isn’t signed in to Varic as the account the app is using/)
  assert.match(R.githubReturnSentence('not_the_initiator'), /press Connect GitHub in the app again/)
  // …and it is the one reason the page can fix from where it stands.
  assert.equal(R.offersSignOut('not_the_initiator'), true)
  assert.equal(R.offersSignOut('exchange_failed'), false)
  // A code that waited through a sign-in ran out or was already used: not a config fault.
  assert.match(R.githubReturnSentence('exchange_failed'), /took too long, or this link was already used/)
  assert.notEqual(R.githubReturnSentence('not_the_initiator'), R.GITHUB_REASONS.not_the_initiator)
  // An unknown code still says something true rather than printing the code.
  assert.match(R.githubReturnSentence('<b>nope</b>'), /didn’t finish connecting/)
  assert.match(PROJECTS, /import \{[^}]*GITHUB_REASONS[^}]*\} from '\.\.\/utils\/githubReturn'/,
    'the projects page grew its own copy of the reasons again')
})

// ── the sign-in in the middle must not eat the query ───────────────────────────────

test('the code and the signed state survive the trip through /login?next=', () => {
  // The gate writes `next=${encodeURIComponent(pathname + search)}`; the login page reads it
  // with `searchParams.get` (one decode) and hands it to `safeNext`, which decodes AGAIN. So
  // the `%3A` in the state arrives here as a bare `:` — legal in a query, and re-encoded by
  // `resumeQuery`. Pinned because the second decode is the kind that mangles a `%` or a `+`
  // silently, and a state that does not verify reads as "your link's signature didn't check
  // out" to someone who did nothing wrong. Neither character can occur in either value.
  const search = `?code=0123abcdef4567890123&state=${encodeURIComponent(STATE)}`
  const gateNext = encodeURIComponent(`/github/finish${search}`)
  const afterLogin = safeNext(new URLSearchParams(`next=${gateNext}`).get('next'), O)
  const url = new URL(afterLogin, O)
  assert.equal(url.pathname, '/github/finish')
  assert.deepEqual(Object.fromEntries(new URLSearchParams(R.resumeQuery(url.search))), {
    code: '0123abcdef4567890123', state: STATE,
  })
})

// ── the service ───────────────────────────────────────────────────────────────────

test('the resume URL is the callback itself, marked resumed, on the API base', () => {
  const url = new URL(githubService.callbackResumeUrl(`code=abc&state=${encodeURIComponent(STATE)}`))
  assert.equal(url.origin, 'https://api.example')
  assert.equal(url.pathname, '/api/agent/workflow/github/oauth/callback/')
  assert.equal(url.searchParams.get('state'), STATE)
  // What stops a loop: an anonymous arrival carrying this is refused, never detoured twice.
  assert.equal(url.searchParams.get('resumed'), '1')
})

test('the service says `desktop` only when asked, so a web start is byte-identical', () => {
  assert.match(SERVICE, /desktop \? \{ desktop: 1 \} : \{\}/)
  assert.match(SERVICE, /oauthStart: \(projectId\?: number, desktop = false\)/)
})

// ── the routes ────────────────────────────────────────────────────────────────────

test('/github/finish needs a session and does NOT need the desktop app', () => {
  // The session gate is the whole mechanism — it is what bounces a signed-out browser through
  // /login?next= and back. The desktop gate would fold a system browser into /get-varic.
  const session = APP.indexOf('<Route element={<RequireCloudSession />}>')
  const desktop = APP.indexOf('<Route element={<RequireDesktopApp />}>')
  const finish = APP.indexOf('path="/github/finish"')
  assert.ok(session > 0 && desktop > session, 'the gate nesting moved — re-read this test')
  assert.ok(finish > session && finish < desktop,
    '/github/finish is not between the session gate and the desktop gate')
  assert.match(FINISH, /export default function GitHubFinishPage/)
  assert.match(FINISH, /window\.location\.replace\(githubService\.callbackResumeUrl\(/)
  assert.match(FINISH, /reason=missing_state/)
})

test('/github/app is outside every gate, and hands over only the resume keys', () => {
  // Its whole point is that this browser needs no Varic account.
  assert.ok(APP.indexOf('path="/github/app"') > APP.lastIndexOf('</Route>'), '/github/app sits inside a gate')
  const page = read('../src/pages/GitHubAppPage.tsx')
  assert.match(page, /resumeQuery\(useLocation\(\)\.search\)/)
  assert.match(page, /githubUrl\(query\)/)
  assert.match(page, /\/github\/finish\?\$\{query\}/, 'no way on for a browser that cannot open the app')
})

test('only an app that says it can finish a connection is asked to', () => {
  const was = globalThis.window
  try {
    for (const [doors, want] of [[undefined, false], [['personal', 'menu'], false], [['personal', 'menu', 'github'], true]]) {
      globalThis.window = { varicCloudHandsBack: doors }
      assert.equal(appFinishesGitHub(), want)
    }
  } finally {
    if (was === undefined) delete globalThis.window
    else globalThis.window = was
  }
  assert.match(SERVICE, /desktop && appFinishesGitHub\(\) \? \{ handoff: 1 \} : \{\}/)
})

test('/github/return is outside every gate', () => {
  // It is where a refusal is READ, in a browser that may be signed out, signed in as somebody
  // else, or not the app. Any gate in front of it is a redirect that drops the reason.
  const ret = APP.indexOf('path="/github/return"')
  assert.ok(ret > APP.lastIndexOf('</Route>'), '/github/return sits inside a gate')
  assert.match(RETURN, /export default function GitHubReturnPage/)
  assert.match(RETURN, /useOpenInApp\(''\)/, 'the way back to the app is gone, or names a destination')
  assert.match(RETURN, /githubReturnSentence\(/)
})

// ── the hook, the hand-off page and the sign-in ───────────────────────────────────

test('the hook tells BOTH the opener and the server that this is the cloud view', () => {
  assert.match(HOOK, /const cloudWindow = isCloudWindowHost\(\)/)
  assert.match(HOOK, /githubService\.oauthStart\(projectId, cloudWindow\)/,
    'the state is not flagged desktop, so a signed-out system browser is refused outright')
  assert.match(HOOK, /openConsent\(url, \{[\s\S]{0,300}?cloudWindow,?\s*\}\)/,
    'the opener cannot tell a system-browser hand-off from a blocked pop-up')
})

test('coming back to the window asks at once, and can revive a trip that timed out', () => {
  // Sign in to Varic, then GitHub, then pick repositories: that outlasts the three-minute
  // poll honestly. The person returning to the app is the best signal there is that the trip
  // may be over, and it costs one read.
  // The app's own "finished" is the other signal (apps/desktop/lib/githubfinish.js).
  assert.match(HOOK, /\['focus', 'varic-github-finished'\]/)
  assert.match(HOOK, /window\.addEventListener\(s, onFocus\)/)
  assert.match(HOOK, /window\.removeEventListener\(s, onFocus\)/)
})

test('the hand-off page closes itself only inside the cloud view', () => {
  // An OLD shell still opens the consent screen as a child window, and that window ends on
  // /open — inside the app, where /open redirects to the app itself: a second copy beside the
  // first. In an ordinary browser the same line would close the tab that has to fire the scheme.
  assert.match(OPEN, /isCloudWindowHost\(\) && window\.opener && window\.opener !== window\)[\s\S]{0,80}window\.close\(\)/)
})

test('the sign-in in the middle says why it is there', () => {
  // The exact route, not a prefix: `/github/finishX` is somebody else's page.
  assert.match(LOGIN, /=== '\/github\/finish'/)
  assert.match(LOGIN, /Sign in to finish connecting GitHub — use the account you use in the app\./)
})

test('the finish page sends its one navigation once, and a stray consent window closes itself', () => {
  const FINISH = readFileSync(new URL('../src/pages/GitHubFinishPage.tsx', import.meta.url), 'utf8')
  const RETURN = readFileSync(new URL('../src/pages/GitHubReturnPage.tsx', import.meta.url), 'utf8')
  // GitHub honours a code once; dev's StrictMode runs an effect twice.
  assert.match(FINISH, /sent\.current\) return[\s\S]{0,80}sent\.current = true[\s\S]{0,120}location\.replace/)
  // An old shell's child window that lands on a failure has a dead button: it closes instead.
  assert.match(RETURN, /isCloudWindowHost\(\) && window\.opener && window\.opener !== window[\s\S]{0,60}window\.close\(\)/)
  assert.match(RETURN, /offersSignOut\(reason\)/)
})
