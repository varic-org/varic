// WHICH GitHub grant does a call ask about? (D2, 2026-09-09.)
//
// D2 answered connect-per-project, and added the thing that changes the data model: a user
// may want to connect a second GitHub account. A user may hold several grants, so
// "the caller's account" stopped being an answer — every call has to NAME one, and the two
// ways of naming are a project (the grant its own connection row holds) and a `connect_id`
// (the grant a consent screen this surface opened produced).
//
// THE BUG THIS PINS: `GET /github/repos/` answered from the user's single account, so a
// brand-new project and the create wizard both rendered "Connected — @octocat" over a
// credential nobody had given them.
//
// The service is EXECUTED, not grepped: its axios import is swapped for a recorder, which is
// enough to run the real parameter-building code. What lives in a React hook or a page is
// asserted on the source below, the `github_consent.test.mjs` precedent — this repo has no
// component test runner.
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
const outDir = mkdtempSync(join(tmpdir(), 'github-scope-test-'))

/** The recorder standing in for `./axios`, plus the type re-export dropped (it is types
 *  only, so nothing at runtime depends on it). Everything else is the real module. */
const HARNESS = `
const api = {
  get: (url, cfg) => { sent.push({ method: 'get', url, params: (cfg || {}).params }); return Promise.resolve({ data: {} }) },
  post: (url, body) => { sent.push({ method: 'post', url, body }); return Promise.resolve({ data: {} }) },
}
`
// The real host-facts module beside it (its only import is a type): `linkRepoLocal` asks it
// which backend the desktop app is on.
writeFileSync(join(outDir, 'runnerStatus.mjs'), transformSync(read('../src/utils/runnerStatus.ts'), {
  loader: 'ts', format: 'esm', define: { 'import.meta.env.VITE_VARIC_WEB_OPERATOR': 'undefined' },
}).code)
const src = read('../src/services/githubService.ts')
  .replace("import api from './axios'", HARNESS)
  .replace("from '../utils/runnerStatus'", "from './runnerStatus.mjs'")
  .replace(/^export \* from '\.\/githubTypes'$/m, '')
  .replace(/^import type \{[\s\S]*?\} from '\.\/githubTypes'$/m, '')
const file = join(outDir, 'githubService.mjs')
writeFileSync(file, 'export const sent = []\n'
  + transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { githubService, sent: calls } = await import(file)
const last = () => calls[calls.length - 1]

const HOOK = read('../src/hooks/useGitHubConnect.ts')
const STATE = read('../src/pages/ProjectsPage/ProjectModal/state.tsx')
const PAGE = read('../src/pages/ProjectsPage.tsx')
const SLOT = read('../src/pages/DevToolsPage/IntegrationsTab/GitHubSlot.tsx')

// ── the listing names a grant, or names nothing ───────────────────────────────────

test('an unscoped listing sends NO hint — which is "unset", not "the user\'s account"', async () => {
  // The create wizard's own call. Sending a hint it does not have would be inventing one;
  // sending none is how it correctly reads "Not connected" until it connects in that session.
  calls.length = 0
  await githubService.repos()
  assert.deepEqual(last().params, {})
})

test('a project-scoped listing asks about THAT project', async () => {
  calls.length = 0
  await githubService.repos({ projectId: 7 })
  assert.deepEqual(last().params, { project_id: 7 })
})

test('a wizard listing asks about the grant ITS OWN round trip produced', async () => {
  calls.length = 0
  await githubService.repos({ connectId: 'abc' })
  assert.deepEqual(last().params, { connect_id: 'abc' })
})

test('an empty hint is DROPPED rather than sent blank', () => {
  // One shape on the wire. A blank `connect_id=` and an absent one mean the same thing to the
  // server, and sending both would give the desktop proxy and the parity gate two to mirror.
  calls.length = 0
  githubService.repos({ projectId: 0, connectId: '' })
  assert.deepEqual(last().params, {})
})

// ── the two writes ────────────────────────────────────────────────────────────────

test('use-grant names the grant and the project whose workspace takes it', async () => {
  calls.length = 0
  await githubService.useGrant('abc', 7)
  assert.deepEqual(last().body, { connect_id: 'abc', project_id: 7 })
  assert.match(last().url, /github\/use-grant\//)
})

test('link-repo sends the repo and nothing else: the token is the workspace\'s (R617)', async () => {
  calls.length = 0
  await githubService.linkRepo(7, 'o/r')
  assert.deepEqual(last().body, { project_id: 7, full_name: 'o/r' })
})

test('disconnect is TOLD which grant to destroy', async () => {
  // It used to take nothing at all, because a person had one GitHub identity. With two, an
  // untargeted delete revokes a work account because somebody removed a personal one.
  calls.length = 0
  await githubService.disconnect({ projectId: 7, connectId: 'abc' })
  assert.deepEqual(last().body, { project_id: 7, connect_id: 'abc' })
  assert.match(last().url, /github\/disconnect\//)
})

// ── the consent URL is always a full round trip ───────────────────────────────────

test('oauthStart returns the connect id beside the url, and never short-circuits', async () => {
  // GitHub's own account picker is the only place a person can choose WHICH account, so a
  // reused grant would make a second one permanently unreachable. There is no cache, no
  // "already connected" branch, and no early return anywhere on this path.
  calls.length = 0
  await githubService.oauthStart(7)
  assert.deepEqual(last().params, { project_id: 7 })
  assert.match(src, /r\.data as GitHubStart/, 'the start response dropped its connect_id')
})

// ── the surfaces, on source ───────────────────────────────────────────────────────

test('every read the hook makes is scoped', () => {
  assert.doesNotMatch(HOOK, /githubService\.repos\(\)/,
    'an unscoped read is back — with several grants the server would have to guess')
  // COUNTED AGAINST ITSELF, not against a number. This used to pin "exactly 2" — the first
  // read and the poll — and a third read (2026-09-21: one last read on the deadline, so a
  // chained install leg is not reported as a browser that never came back) broke it while
  // being exactly the thing the test wants. The claim was never how many reads there are; it
  // is that every one of them carries this surface's scope.
  const all = (HOOK.match(/githubService\.repos\(/g) || []).length
  const scoped = (HOOK.match(/githubService\.repos\(\{ projectId, connectId/g) || []).length
  assert.equal(scoped, all, 'a read appeared that does not ask the same scoped question')
  assert.ok(all >= 2, 'the first read and the poll must both be here')
})

test('the connect id is captured BEFORE the consent window opens', () => {
  // Otherwise the poll started below it closes over the previous grant and settles on the
  // account the user was replacing.
  assert.match(HOOK, /connectRef\.current = connect_id[\s\S]{0,400}?openConsent\(/,
    'the poll can settle on the grant from before this connect')
})

test('a switched-off surface DROPS its connect id', () => {
  // The create modal stays mounted, so a grant carried across a close would open the NEXT
  // project's wizard already reading "Connected — @you" over a project given nothing: the
  // inheritance D2 rejected, rebuilt in client state.
  assert.match(HOOK, /if \(!enabled\)[\s\S]{0,400}?connectRef\.current = ''/,
    'a closed wizard keeps the previous project\'s grant')
})

test('the wizard reads NO project and edit reads ITS OWN — one call, two surfaces', () => {
  // The create wizard has no `initialValues`, so the id is `undefined` and the read carries no
  // project: the server answers `unset`, which is why a brand-new project says "Not connected"
  // instead of inheriting a badge for a credential nobody gave it.
  //
  // EDIT NAMES THE PROJECT, and must — *"when edit .. we should allow to change repo"*. Its
  // grant is the one that project's OWN connection row holds; reading the user's accounts and
  // picking one would be the R288 rung rebuilt at the read side, one screen over.
  assert.match(STATE, /useGitHubConnect\(\{ enabled: githubEnabled, projectId: initialValues\?\.id \}\)/,
    'the modal stopped asking about the grant it means — either the wizard resolves one from '
    + 'somewhere it has no right to, or editing lost the picker again')
})

test('the wizard saves its GitHub as the workspace\'s, never in the create body (R617)', () => {
  assert.match(STATE, /github\.connectId \|\| undefined/, 'the wizard drops the grant it made')
  assert.match(PAGE, /githubService\.useGrant\(githubConnectId, project\.id\)/,
    'the wizard\'s grant no longer reaches the workspace')
  assert.match(PAGE, /connectionService\.create\(\{[\s\S]{0,120}integration: 'github'/,
    'a pasted token no longer reaches the workspace')
  assert.doesNotMatch(PAGE, /createProject\([^)]*githubToken/, 'the create body carries a GitHub token')
})

test('an edited repository is written by link-repo, never by the project PATCH alone', () => {
  // THE MIRROR IS WHY. `PATCH /projects/{id}/` sets `Project.github_repo` and revalidates, and
  // it does not touch the connection row's `public_config.repo` — the write-through display
  // mirror the workflow builder prefills from and `_projects_for_repo` matches webhooks on. A
  // repo changed by the PATCH alone leaves that mirror naming the PREVIOUS repository, which
  // is the disagreement R177 v2 exists to forbid. `link-repo` does all three writes at once,
  // re-reading the live grant on the way, and it is the same call the wizard and Integrations
  // already spend — a third copy of the sequence is the one that would rot.
  assert.match(STATE, /githubService\.linkRepo\(initialValues!\.id, relinkTo\)/,
    'editing a repository stopped going through link-repo — the connection row now names a '
    + 'repository the project no longer uses')
  assert.match(STATE, /isEditMode && editRepoControl === 'picker'/,
    'the relink lost its guard: a typed repo under a grant that cannot list anything would be '
    + 'sent to link-repo, which 409s it, and editing would fail because GitHub is not connected')
})

test('the Integrations row scopes both of its writes to the grant on screen', () => {
  assert.match(SLOT, /disconnect\(\{ projectId, connectId: gh\.connectId \}\)/,
    'disconnect names no grant — it would revoke whichever the server found first')
  assert.match(SLOT, /linkRepo\(projectId, pick\)/,
    'the repo pick writes more than the repo')
})
