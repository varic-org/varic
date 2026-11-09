// THE DOOR A CONNECTED GRANT HAD NO CONTROL FOR.
//
// A real report, 2026-09-22. The maintainer connected GitHub, created a second project weeks
// later, and needed a THIRD repository. The wizard drew "Connected — @login" over a picker
// listing the two repositories the grant already covered, and `canConnect: false` on that
// branch means `GitHubStep` renders no action button at all — so there was nothing on the
// screen that could reach the one page where repository access is granted. His only roads were
// the Integrations tab of a DIFFERENT, already-created project, or github.com by hand.
//
// WHY IT WAS INVISIBLE FOR TWELVE DAYS: the Connect bug was masking it. While `url` was the
// install page, pressing Connect over an installed App landed on GitHub's *Configure* screen —
// which is exactly where repositories are added. A dead end was accidentally serving as this
// screen's only repo-management door. #760 fixed the dead end and the missing door surfaced.
//
// WHAT THESE TESTS PIN, and none of it is words:
//   - the control is offered exactly where a LIST is on screen that could be missing something
//   - it did NOT become a fourth `connectAction` — `GITHUB_DOORS` stays three keys, and
//     `github_authorize_door.test.mjs` is protecting a real bug with that exhaustiveness
//   - `incomplete` keeps its ONE door and does not grow a second
//   - both surfaces open `install`, and say the same words while doing it
//
// A REACT-FREE LEAF (the `github_step.test.mjs` pattern) plus SOURCE assertions for the render
// half, which is the `github_consent.test.mjs` precedent: this repo has no component-test
// runner for the TS apps, so placement is caught by reinstatement, not by a renderer.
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
const outDir = mkdtempSync(join(tmpdir(), 'github-manage-repos-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const read = (rel) => readFileSync(join(here, rel), 'utf8')

const W = await load('../src/pages/ProjectsPage/ProjectModal/githubStatus.ts', 'githubStatus.mjs')
const status = (grant, phase = 'idle', input) => W.githubStepStatus(grant, phase, input)

// The Integrations leaf is read as TEXT rather than executed: it imports `./credentialState`,
// a directory this file has no reason to compile for one string constant
// (`github_connect.test.mjs` pays that price because it runs the functions).
const declared = (rel) => read(rel).match(/export const MANAGE_REPOS = '([^']*)'/)?.[1]

const GRANTS = [null, 'unset', 'connected', 'pending', 'revoked', 'incomplete']

// ── the state that had nothing to press ───────────────────────────────────────────

test('a CONNECTED grant offers the way to a repository the grant does not cover', () => {
  const s = status('connected', 'idle', { login: 'octocat' })
  // The state's own claim is unchanged: nothing is wrong, so there is no Connect button.
  assert.equal(s.canConnect, false, 'the primary Connect button came back on a live grant')
  assert.ok(s.manageRepos.length > 0,
    'a connected wizard has no control that reaches the install page — the reported gap: the '
    + 'picker lists the grant, and a repository outside it is unreachable from this screen')
})

test('the control appears exactly where a LIST is on screen, and nowhere else', () => {
  // The invariant, not the enumeration: this is an escape hatch at the bottom of a list, so a
  // state with no list has nothing for it to sit under. `pending` hides the field entirely and
  // `text` states let you type any repository already — in both, a second door is noise.
  for (const grant of GRANTS) {
    const s = status(grant)
    assert.equal(
      s.manageRepos.length > 0, s.repoField === 'picker',
      `${grant} offers the control ${s.manageRepos ? 'with' : 'without'} a picker to sit under`,
    )
  }
  for (const phase of ['connecting', 'abandoned']) {
    assert.equal(status('connected', phase).manageRepos, '',
      `a round trip in ${phase} is offering a second trip`)
  }
})

test('INCOMPLETE keeps its one door and does not grow a second', () => {
  // That state's whole point is that it HAS a working door — "Choose repositories", the same
  // install page. A second control beside it would be the same act, twice, under two names.
  const s = status('incomplete')
  assert.equal(s.connectLabel, 'Choose repositories')
  assert.equal(s.connectAction, 'install')
  assert.equal(s.manageRepos, '', 'incomplete now offers the install page under two labels')
})

// ── it is NOT a fourth door ───────────────────────────────────────────────────────

test('the new control did not widen connectAction — the door map stays three keys', () => {
  // `github_authorize_door.test.mjs` asserts this map is exhaustive and that no two actions
  // share a door, and that exhaustiveness is protecting a real bug: the ternary it replaced
  // sent every unrecognised action to `connect`, which is the door that dead-ends once the App
  // is installed. A "manage repositories" action would have been the fourth key.
  assert.deepEqual(Object.keys(W.GITHUB_DOORS).sort(), ['authorize', 'connect', 'install'])
  for (const grant of GRANTS) {
    for (const phase of ['idle', 'connecting', 'abandoned']) {
      assert.ok(W.GITHUB_DOORS[status(grant, phase).connectAction],
        `${grant}/${phase} names an action with no door`)
    }
  }
  // And the connected branch's own action is untouched — the label it carries is a SEPARATE
  // field precisely so this one did not have to move.
  assert.equal(status('connected').connectAction, 'connect')
})

// ── the wizard draws it UNDER the picker ──────────────────────────────────────────

test('the wizard renders it inside the picker branch, wired to the install door', () => {
  // ASSERTED ON SOURCE TEXT (`github_consent.test.mjs` / `project_step_gate.test.mjs`
  // precedent). It does not prove what the browser paints; it catches the regression BY
  // REINSTATEMENT.
  //
  // IT BELONGS IN `fields.tsx`, NOT `GitHubStep.tsx`, and that is the whole placement claim:
  // `steps.tsx` draws `<GitHubStep>` and then `{repoField}`, so anything added to the step
  // renders ABOVE the list. "The one you want isn't here" only reads under the list it is
  // about.
  const F = read('../src/pages/ProjectsPage/ProjectModal/fields.tsx')
  const picker = F.slice(F.indexOf("githubStatus.repoField === 'picker'"), F.indexOf('EDIT MODE'))
  assert.match(picker, /githubStatus\.manageRepos/,
    'the wizard picker lost its escape hatch — a repository outside the grant is unreachable '
    + 'from the create wizard again')
  assert.match(picker, /onClick=\{github\.install\}/,
    'the control is pointed somewhere other than the install page, which is the ONLY place on '
    + 'github.com where repository access is granted')
  // Under the picker, not above it.
  assert.ok(picker.indexOf('<GitHubRepoPicker') < picker.indexOf('githubStatus.manageRepos'),
    'the escape hatch is drawn above the list it is an escape from')
  // And the step above it stays as it was: one button, gated on `canConnect`.
  const S = read('../src/pages/ProjectsPage/ProjectModal/GitHubStep.tsx')
  assert.doesNotMatch(S, /manageRepos/,
    'the control moved into the step, where it renders above the picker')
})

// ── the Integrations picker gets the same answer in the same words ────────────────

test('the Integrations picker offers it too, opening the same door', () => {
  // NOT SYMMETRY. The row's kebab does hold this door — but it is named
  // `Add another organization…`, which does not say "repository", and it is the door for a row
  // AT REST. The miss is discovered at the list, with the picker open, and that is where the
  // answer has to be. The kebab item is untouched.
  const SLOT = read('../src/pages/DevToolsPage/IntegrationsTab/GitHubSlot.tsx')
  const picking = SLOT.slice(SLOT.indexOf('{picking && ('), SLOT.indexOf('{confirmingRemove &&'))
  assert.match(picking, /MANAGE_REPOS/, 'the Integrations picker lost its escape hatch')
  assert.match(picking, /onClick=\{gh\.install\}/,
    'the Integrations control points somewhere other than the install page')
  assert.ok(picking.indexOf('<GitHubRepoPicker') < picking.indexOf('MANAGE_REPOS'),
    'the escape hatch is drawn above the list it is an escape from')
  // The at-rest door survives: this is a second PLACE to press, not a replacement.
  assert.match(SLOT, /install: 'Add another organization…'/,
    'the kebab item this feature is NOT replacing was rewritten or removed')
})

// ── every picker in the product, not two of the three ─────────────────────────────

test('ALL THREE repository pickers offer it, and all three open the same door', () => {
  // THE THIRD ONE IS THE EDIT PANEL, and it needs this more than the wizard does: it has no
  // GitHub row at all — no status line, no Connect button, nothing that could ever reach the
  // install page — so somebody repointing an existing project at a repository outside the grant
  // had no control on the screen AND no sentence explaining the absence. Shipping the other two
  // without it would make R397 half-true, which is worse than a narrower claim: it tells the
  // next reader the job is done.
  const F = read('../src/pages/ProjectsPage/ProjectModal/fields.tsx')
  const SLOT = read('../src/pages/DevToolsPage/IntegrationsTab/GitHubSlot.tsx')
  const cut = (src, from, to) => src.slice(src.indexOf(from), src.indexOf(to))
  const surfaces = [
    // name, source slice, the label expression, the hook handle the door hangs off
    ['the create wizard', cut(F, "githubStatus.repoField === 'picker'", 'EDIT MODE'),
      /githubStatus\.manageRepos/, /onClick=\{github\.install\}/],
    ['the edit panel', cut(F, 'EDIT MODE', 'const folderField'),
      /githubStatus\.manageRepos/, /onClick=\{github\.install\}/],
    ['the Integrations row', cut(SLOT, '{picking && (', '{confirmingRemove &&'),
      /MANAGE_REPOS/, /onClick=\{gh\.install\}/],
  ]
  for (const [name, src, label, door] of surfaces) {
    assert.ok(src.length > 0, `${name}: the slice this test reads has moved`)
    assert.match(src, /<GitHubRepoPicker/, `${name}: no picker here any more`)
    assert.match(src, label, `${name} lists the grant and offers no way past it`)
    assert.match(src, door,
      `${name} points somewhere other than the install page — the ONLY place on github.com `
      + 'where repository access is granted')
    assert.ok(src.indexOf('<GitHubRepoPicker') < src.search(label),
      `${name} draws the escape hatch above the list it is an escape from`)
  }
})

test('the two surfaces say the same words, because they are two copies of one string', () => {
  // The two leaves are deliberately separate — `githubStatus.ts` describes an ACCOUNT before a
  // project exists, `githubConnect.ts` a project that exists and can be rejected — and they
  // already hold byte-identical copies of the `connecting` lane for that reason. A test is what
  // keeps the copies honest; sharing the module would be one function answering to two records.
  const integrations = declared('../src/pages/DevToolsPage/IntegrationsTab/githubConnect.ts')
  assert.ok(integrations, 'the Integrations copy of the label is gone')
  assert.equal(W.MANAGE_REPOS, integrations,
    'the wizard and Integrations drifted into two names for one door')
  assert.equal(status('connected').manageRepos, W.MANAGE_REPOS)
})

test('the words name the job, not the mechanism', () => {
  const label = W.MANAGE_REPOS
  assert.match(label, /repositor/i, 'the control stopped naming what the person is looking for')
  // The person wants a repository they cannot see. They are not thinking about App
  // installations, permissions or grants-as-a-noun, and a control that opens with those words
  // is one they have to decode before they can believe it is for them.
  for (const jargon of [/install/i, /permission/i, /app\b/i, /oauth/i, /organization/i]) {
    assert.doesNotMatch(label, jargon,
      `the label is naming the mechanism (${jargon}) instead of the job`)
  }
})
