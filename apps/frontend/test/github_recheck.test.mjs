// THE LIST NOTHING PUSHES, AND THE BUTTON THAT ASKS AGAIN.
//
// There is no `installation` webhook. Every repository list this app draws is a PULL, so the
// one on screen is exactly as old as the last time something asked — and the ordinary journey
// is: open the wizard, fail to find the repo, go to github.com, grant it, come back to the
// same stale list. Until this, a REMOUNT was the only refresh the create wizard or the edit
// panel had; only the Integrations row ever carried a `Check again` (`GitHubSlot.tsx` →
// `gh.reload()`).
//
// WHAT THESE TESTS PIN, and none of it is decoration:
//   - the control is on BOTH pickers that had none — the create wizard's and the edit panel's
//   - it cannot double-fire, because one press is a live fan-out of up to 81 github.com calls
//   - A FAILED RE-CHECK DOES NOT BLANK THE LIST (R299). This is the one that would render
//     perfectly wrong: `reload()`'s catch clears `repos`, `grant` and `login`, which is right
//     for a FIRST read and turns a flaky network into "you granted access to no repositories"
//     on a re-check. The two paths are separate on purpose and this asserts they stayed so.
//   - the picker does not blank while a check runs — the user's current selection survives it
//   - `MANAGE_REPOS` still says exactly what it said: the hatch was RESHAPED, not relabelled,
//     and `github_manage_repos.test.mjs` is the test that owns its words
//
// A REACT-FREE LEAF (`github_step.test.mjs` pattern) for the copy, plus SOURCE assertions for
// the render half (`github_consent.test.mjs` / `github_manage_repos.test.mjs` precedent): this
// repo has no component-test runner for the TS apps, so placement is caught by reinstatement.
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
const outDir = mkdtempSync(join(tmpdir(), 'github-recheck-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const read = (rel) => readFileSync(join(here, rel), 'utf8')

const C = await load('../src/pages/ProjectsPage/ProjectModal/recheck.ts', 'recheck.mjs')
const W = await load('../src/pages/ProjectsPage/ProjectModal/githubStatus.ts', 'githubStatus.mjs')

const FIELDS = read('../src/pages/ProjectsPage/ProjectModal/fields.tsx')
const ROWS = read('../src/pages/ProjectsPage/ProjectModal/RepoCheck.tsx')
const HOOK = read('../src/hooks/useGitHubConnect.ts')

const cut = (src, from, to) => {
  const a = src.indexOf(from)
  const b = src.indexOf(to)
  assert.ok(a >= 0 && b > a, `the slice ${from} … ${to} has moved`)
  return src.slice(a, b)
}

// The two pickers that had NO way to re-read their list. The Integrations row is excluded on
// purpose: it has carried `Check again` since the row was built, and that one asks the same
// question this does.
const SURFACES = [
  ['the create wizard', cut(FIELDS, "githubStatus.repoField === 'picker'", 'EDIT MODE')],
  ['the edit panel', cut(FIELDS, 'EDIT MODE', 'const folderField')],
]

// ── the control exists, on both surfaces ──────────────────────────────────────────

test('both pickers that had no way to re-read their list now have one', () => {
  for (const [name, src] of SURFACES) {
    assert.match(src, /<GitHubRepoPicker/, `${name}: no picker here any more`)
    assert.match(src, /<RepoCheckRow/,
      `${name} lost its re-check — after granting a repository on github.com the list is stale `
      + 'until a remount, which is the whole reported gap')
    assert.match(src, /onCheck=\{github\.recheck\}/,
      `${name} points its re-check somewhere other than the hook's re-check path`)
  }
})

test('the re-check sits ABOVE the list and the escape hatch BELOW it', () => {
  // Order is the claim. "How old is this?" belongs beside the label, where a reader meets the
  // field; "the one you want isn't here" only reads under the list it is an escape from.
  for (const [name, src] of SURFACES) {
    assert.ok(src.indexOf('<RepoCheckRow') < src.indexOf('<GitHubRepoPicker'),
      `${name} draws the re-check under the list instead of in the field's header`)
    assert.ok(src.indexOf('<GitHubRepoPicker') < src.indexOf('<RepoHatch'),
      `${name} draws the escape hatch above the list it is an escape from`)
  }
})

test('it re-reads rather than re-connecting — `reload` is not the door either', () => {
  // `gh.reload()` is what the Integrations row presses, and on THIS surface it is the wrong
  // door: its catch blanks the list (see below). `connect`/`install` are round trips to
  // github.com and would take the user off the half-filled wizard for a refresh.
  for (const [name, src] of SURFACES) {
    assert.doesNotMatch(src, /onCheck=\{github\.(reload|connect|install|authorize)\}/,
      `${name} wired its re-check to a door that either blanks the list or leaves the page`)
  }
})

// ── in flight: disabled, and the list stays ───────────────────────────────────────

test('a check in flight disables the control', () => {
  // One press is a LIVE fan-out to github.com — `/user/installations` plus a page walk of each
  // installation, up to 1 + 8×10 calls, with no cache anywhere. A double press spends a third
  // party's rate limit twice for the same answer.
  const row = cut(ROWS, 'export function RepoCheckRow', 'export interface RepoCheckNotesProps')
  assert.match(row, /disabled=\{disabled \|\| checking\}/,
    'the re-check button stays pressable while its own request is in flight')
  assert.match(row, /checking \? CHECKING_LABEL : CHECK_LABEL/,
    'the button does not say what it is doing while it does it')
  assert.equal(C.CHECKING_LABEL, 'Checking…')
  assert.equal(C.CHECK_LABEL, 'Check again')
})

test('the hook refuses a second press even before a re-render', () => {
  // The button's `disabled` is the half the USER sees; two presses in the same tick both read
  // the pre-render state, so the guard that actually holds is a ref in the hook.
  const fn = cut(HOOK, 'const recheck = useCallback', 'useEffect(() => {')
  assert.match(fn, /if \(rechecking\.current\) return/,
    'the re-check can fire twice concurrently — one press is up to 81 github.com calls')
  assert.match(fn, /rechecking\.current = true/)
  assert.match(fn, /rechecking\.current = false/, 'the in-flight guard is never released')
  // RELEASED UNCONDITIONALLY. The guard is about this hook's one in-flight request, not about
  // whose answer it was — so a release that only runs for the CURRENT scope leaves the button
  // dead for the rest of the modal's life the first time somebody closes a panel mid-check.
  const release = fn.slice(fn.indexOf('.finally('))
  assert.ok(!release.includes('gen.current'),
    'the in-flight guard is released only on some condition — a re-check that outlived its '
    + 'own panel then holds the button down forever')
})

test('the picker keeps its list and its selection while a check runs', () => {
  // A spinner in place of the list would throw away the repository the user had already
  // chosen, for a refresh they asked for as an afterthought. `checking` must reach the BUTTON
  // and nothing else — the only other thing it may do is stop an in-flight list from being
  // read as "none granted".
  for (const [name, src] of SURFACES) {
    const picker = src.slice(src.indexOf('<GitHubRepoPicker'), src.indexOf('<RepoCheckNotes'))
    assert.doesNotMatch(picker, /github\.checking/,
      `${name} gates the picker itself on the in-flight flag — the list blanks mid-check`)
  }
  // And the hook keeps the two flags apart. `loading` is "we have no answer at all" and is
  // what a surface would key a skeleton off; a re-check must never raise it.
  const fn = cut(HOOK, 'const recheck = useCallback', 'useEffect(() => {')
  assert.doesNotMatch(fn, /setLoading/,
    'the re-check drives `loading`, the first-read flag — every surface reading it blanks')
})

// ── R299: a list that failed to refresh is not an empty account ───────────────────

test('a FAILED re-check does not clear the repo list', () => {
  // THE ONE THAT RENDERS PERFECTLY WRONG. `reload()`'s catch sets `grant = null` and empties
  // `repos`/`login`/`linkedProjects` — correct for a FIRST read, where drawing a stale
  // "Connected — @you" over a 409 invites a user to redo a connection they already have. On a
  // re-check the user is looking at a working list and pressed a button: wiping it turns a
  // network blip into "you granted access to no repositories", the single sentence the whole
  // `GitHubRepos` shape exists to avoid saying by accident.
  const fn = cut(HOOK, 'const recheck = useCallback', 'useEffect(() => {')
  const failure = fn.slice(fn.indexOf('.catch('))
  for (const blank of ['setRepos([])', 'setGrant(null)', "setLogin('')", 'setLinkedProjects(0)']) {
    assert.ok(!failure.includes(blank),
      `a failed re-check runs ${blank} — the list the user is standing on is wiped by a blip`)
  }
  assert.match(failure, /setCheckFailed\(true\)/,
    'a failed re-check says nothing at all — the list is silently left undated and unexplained')
  // The first-read path is UNCHANGED — this feature split the two rather than editing one.
  const reload = cut(HOOK, 'const reload = useCallback', '// THE RE-CHECK')
  assert.match(reload, /setGrant\(null\); setRepos\(\[\]\); setLogin\(''\)/,
    'the FIRST read stopped blanking on failure — a stale “Connected” over a 409 is back')
})

test('the failure sentence names the age of the list it did not replace', () => {
  const at = Date.parse('2026-09-22T12:00:00Z')
  const four = C.staleNotice(at, at + 4 * 60000)
  assert.match(four, /4 minutes ago/, 'the stale notice does not say how old the list is')
  assert.match(four, /GitHub/, 'the stale notice does not say what went wrong')
  assert.equal(C.staleNotice(at, at + 61 * 60000), 'We couldn’t reach GitHub. This list is from 1 hour ago.')
  assert.equal(C.staleNotice(at, at + 20000), 'We couldn’t reach GitHub. This list is from less than a minute ago.')
  // Nothing read yet: it cannot date a list that never landed, so it does not try.
  assert.doesNotMatch(C.staleNotice(0, at), /from/)
})

test('a failed re-check RENDERS the stale sentence, over the list it did not replace', () => {
  // THE CLAIM IS THAT SOMETHING IS DRAWN, and an ordering check on the source cannot tell
  // `if (checkFailed) return <Text>{staleNotice(…)}</Text>` from `if (checkFailed) return null`
  // — both mention `checkFailed`, and only one of them is R299. So slice the branch itself and
  // assert what it puts on screen. Deleting the branch moves the slice and fails loudly.
  const notes = cut(ROWS, 'export function RepoCheckNotes', 'export interface RepoHatchProps')
  const failBranch = cut(notes, 'if (checkFailed)', 'const found =')
  assert.match(failBranch, /staleNotice\(checkedAt\)/,
    'the failure branch draws something other than the sentence naming the list’s age — a '
    + 'failed re-check that renders nothing is R299 with the evidence removed')
  assert.match(failBranch, /role="alert"/,
    'the failure is drawn but never announced')
})

test('the notes under the list are at most one line, and usually none', () => {
  const notes = cut(ROWS, 'export function RepoCheckNotes', 'export interface RepoHatchProps')
  assert.ok(notes.indexOf('checkFailed') < notes.indexOf('newRepoNotice'),
    'a stale list can print "3 new repositories" from the read BEFORE the one that failed')
  assert.match(notes, /if \(!found\) return null/,
    'a check that found nothing prints a banner — the refreshed stamp is the receipt')
  assert.equal(C.newRepoNotice(0), '', 'nothing new is a banner')
  assert.equal(C.newRepoNotice(1), '1 new repository')
  assert.equal(C.newRepoNotice(3), '3 new repositories')
})

test('what is NEW is counted by name, never by length', () => {
  // A grant that gained one repository and lost another is the same count and not the same
  // list — and "nothing new" over the repository somebody is standing there waiting for is the
  // exact failure this control exists to fix.
  const fn = cut(HOOK, 'const recheck = useCallback', 'useEffect(() => {')
  assert.match(fn, /new Set\(reposRef\.current\.map\(r => r\.full_name\)\)/)
  assert.match(fn, /d\.repos\.filter\(r => !before\.has\(r\.full_name\)\)\.length/,
    'the delta is computed from list LENGTH — a swap reads as no change')
})

// ── the stamp: the honest half of a button that re-reads ──────────────────────────

test('the field says how old its list is, and every read dates it', () => {
  const at = Date.parse('2026-09-22T12:00:00Z')
  assert.equal(C.checkedStamp(at, at + 5000), 'Checked just now')
  assert.equal(C.checkedStamp(at, at + 4 * 60000), 'Checked 4 min ago')
  assert.equal(C.checkedStamp(0, at), '', 'a list that never landed is being dated anyway')
  // STAMPED IN `read`, not in the button's handler: a stamp only the button set would read
  // "Checked 6 minutes ago" over a list the connect poll refreshed a second ago.
  const reader = cut(HOOK, 'const read = useCallback', 'const reload = useCallback')
  assert.match(reader, /setCheckedAt\(Date\.now\(\)\)/,
    'only some paths date the list they put on screen')
  for (const [name, src] of SURFACES) {
    // THE ROW, NOT ANYWHERE ON THE SURFACE. A bare `checkedAt={github.checkedAt}` search is
    // satisfied by `<RepoCheckNotes>` further down, so the stamp could be cut from the button
    // on either surface with the assertion still green — which is a check that cannot tell the
    // two cases apart. Slice the element that draws the stamp and read its own prop.
    const row = cut(src, '<RepoCheckRow', '/>')
    assert.match(row, /checkedAt=\{github\.checkedAt\}/,
      `${name} draws a "Check again" button over a list it will not say the age of`)
    assert.match(row, /checking=\{github\.checking\}/,
      `${name}'s button does not know when its own request is in flight`)
  }
})

test('a scope change drops the previous surface\'s answers, and the reads still in the air', () => {
  // THE MODAL STAYS MOUNTED across close and reopen, and every read here lands a round trip
  // after it was fired. So closing project A's panel mid-check and opening project B's is the
  // ordinary path by which A's repositories, A's `2 new repositories` and — worst — A's
  // `checkedAt` are written into B's screen: `read` stamps `Date.now()`, so B's picker does not
  // merely show the wrong list, it dates it as freshly read about B.
  const effect = cut(HOOK, 'useEffect(() => {', 'useEffect(() => stop')
  assert.match(effect, /gen\.current \+= 1/,
    'nothing marks the scope change, so an answer already on the wire still counts as current')
  for (const cleared of ['setCheckedAt(0)', 'setCheckFailed(false)', 'setNewRepos(0)']) {
    assert.ok(effect.includes(cleared),
      `a scope change leaves ${cleared.slice(3, -4)} behind — the next project inherits it`)
  }
  // `checking` is deliberately NOT in that list: it describes a request that is still really in
  // flight, and clearing it would re-enable a button `rechecking.current` still refuses.
  assert.ok(!effect.includes('setChecking(false)'),
    'a scope change re-enables the re-check button while the hook still refuses to fire it — '
    + 'pressable and dead')
  // And the clear must not be inside the `!enabled` half: a projectId SWITCH with the modal
  // still open never reaches that branch.
  const off = effect.slice(effect.indexOf('if (!enabled)'))
  for (const cleared of ['setCheckedAt(0)', 'setNewRepos(0)']) {
    assert.ok(!off.includes(cleared),
      `${cleared} runs only when the modal CLOSES — switching projectId keeps the old answer`)
  }
})

test('every read checks it is still the current scope before it writes', () => {
  // A generation and not an abort: the request is already paid for on github.com's side. What
  // matters is that a late answer never writes. All of them — the first read, the re-check,
  // the connect poll's tick and its one last read at the deadline — go through `read`, which
  // is what stamps `checkedAt`, so one unguarded caller is enough to date a stranger's list.
  const calls = HOOK.split('githubService.repos(').slice(1)
  assert.ok(calls.length >= 4, `only ${calls.length} repo reads found — the shape moved`)
  calls.forEach((chunk, i) => {
    // THE SUCCESS HANDLER SPECIFICALLY. A guard in the `.catch` is not the same claim and
    // would let `.then(read)` through — the failure path blanks, which is survivable; the
    // success path WRITES A STRANGER'S LIST AND DATES IT, which is the defect.
    const cut = chunk.indexOf('.catch(')
    const success = cut > 0 ? chunk.slice(0, cut) : chunk.slice(0, 700)
    assert.match(success, /gen\.current/,
      `repo read #${i + 1} writes its answer without checking whose question it was — close a `
      + 'panel mid-flight and it lands in the next project it can find')
  })
  // Captured BEFORE the request leaves, in each of the four starting points (the fourth is the
  // read a returning window's `focus` makes). Read inside the `.then` it would always equal
  // itself and guard nothing.
  assert.equal((HOOK.match(/const mine = gen\.current/g) || []).length, 4,
    'a read captures the generation after its own request resolved, which guards nothing')
})

test('the re-check clears its own previous answer on the way IN, and a good read clears the failure', () => {
  const fn = cut(HOOK, 'const recheck = useCallback', 'useEffect(() => {')
  const before = fn.slice(0, fn.indexOf('githubService.repos('))
  assert.match(before, /setNewRepos\(0\)/,
    '"1 new repository" from the previous press stays on screen for the whole of this one')
  const reader = cut(HOOK, 'const read = useCallback', 'const reload = useCallback')
  assert.match(reader, /setCheckFailed\(false\)/,
    'a list that lands successfully leaves the previous failure’s red sentence under it')
})

// ── zero repositories granted: a sentence, not an empty list ──────────────────────

test('a connected grant with nothing granted says so instead of showing an empty picker', () => {
  // `githubStepStatus` still answers `picker` here and that is deliberate — it describes the
  // GRANT and knows nothing about how many repositories came back, so the count is the caller's
  // question. An empty `SearchSelect` says "No repositories match", which reads as a search
  // that was too narrow when the truth is that no amount of typing will help.
  assert.equal(W.githubStepStatus('connected').repoField, 'picker')
  assert.match(C.NO_REPOS, /no repositories/i)
  for (const [name, src] of SURFACES) {
    assert.match(src, /github\.repos\.length === 0 && !github\.checking/,
      `${name} draws an empty picker over a grant that covers nothing`)
    assert.match(src, /\{NO_REPOS\}/, `${name} has no sentence for the empty grant`)
    assert.match(src, /promoted=\{github\.repos\.length === 0\}/,
      `${name} leaves the only thing to do on the screen as a ghost link under an empty box`)
  }
  // PROMOTED means a real button. A ghost link under a box nobody can use is a road sign with
  // no road: in this one state the hatch IS the control, because it is the only thing to do.
  const hatch = ROWS.slice(ROWS.indexOf('export function RepoHatch'))
  const promoted = hatch.slice(hatch.indexOf('if (promoted)'), hatch.indexOf('return (\n    <Flex'))
  assert.match(promoted, /variant="outline"/,
    'the hatch stays a quiet link over a picker that lists nothing')
})

// ── the hatch was RESHAPED, not relabelled ────────────────────────────────────────

test('the words of the escape hatch are untouched, in both copies', () => {
  // THE LABEL IS NOT THIS FEATURE'S TO CHANGE. It names the job rather than the mechanism and
  // `github_manage_repos.test.mjs` owns its wording; all that moved here is the frame. Asserted
  // again from this side so a redesign of the row cannot quietly take the string with it.
  const declared = (rel) => read(rel).match(/export const MANAGE_REPOS = '([^']*)'/)?.[1]
  const integrations = declared('../src/pages/DevToolsPage/IntegrationsTab/githubConnect.ts')
  assert.equal(W.MANAGE_REPOS, 'Grant access to another repository…')
  assert.equal(integrations, W.MANAGE_REPOS,
    'the reshaped hatch drifted the two copies of its label apart')
  for (const [name, src] of SURFACES) {
    assert.match(src, /label=\{githubStatus\.manageRepos\}/,
      `${name} stopped taking the hatch's words from the one constant that holds them`)
    assert.match(src, /onClick=\{github\.install\}/,
      `${name} points the hatch somewhere other than the install page, which is the ONLY place `
      + 'on github.com where repository access is granted')
  }
})

test('the lead-in is a question the reader is already asking, and it is not the label', () => {
  assert.equal(C.MISSING_REPO, 'Missing a repository?')
  assert.notEqual(C.MISSING_REPO, W.MANAGE_REPOS)
  // The lead-in sits BEFORE the link — it is the question, the label is the answer.
  const hatch = ROWS.slice(ROWS.indexOf('export function RepoHatch'))
  assert.ok(hatch.indexOf('{MISSING_REPO}') < hatch.lastIndexOf('{label}'),
    'the question is drawn after the answer it introduces')
})
