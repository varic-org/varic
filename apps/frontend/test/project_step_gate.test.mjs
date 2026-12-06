// WHICH STEP EACH BUTTON ANSWERS TO in the create-project wizard.
//
// A REACT-FREE LEAF for the same reason `githubStatus.ts` is one: the wrong answer here renders
// perfectly. A Next button disabled by a field that is not on the screen looks exactly like a
// Next button you have not earned yet — there is nothing red, nothing missing, and no way for
// the user to learn what to do. That is strictly worse than the bug it would come from.
//
// The rule these tests pin: A STEP MAY ONLY BE GATED ON FIELDS IT DRAWS. Repository moved to the
// Configure step (a first-time GitHub connect happens there, so a picker offered a step earlier
// could only ever be free text), so `Project` stopped answering for it — Create answers for it,
// and Create is on the same step as the field.
//
// Run: npm test -w apps/frontend

import { loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'step-gate-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const G = await load('../src/pages/ProjectsPage/ProjectModal/stepGate.ts', 'stepGate.mjs')

/** A cloud project with a name and nothing else — the shape the wizard is in most of the time. */
const cloud = (over = {}) => ({
  isNameEmpty: false,
  isDesktopLocal: false,
  folderReady: false,
  isRepoValid: true,
  isRepoMissing: false,
  envInvalid: false,
  harnessMissing: false,
  serverUnready: false,
  ...over,
})

const local = (over = {}) => cloud({ isDesktopLocal: true, folderReady: true, ...over })

// ── the Project step gates on what the Project step draws ─────────────────────────

test('a name alone earns Next out of the Project step on cloud', () => {
  // The whole point of the move: step 2 is Name and nothing else, so a filled name is the
  // complete answer to it.
  assert.equal(G.canLeaveProjectStep(cloud()), true)
})

test('an empty name still holds Next, in both flows', () => {
  assert.equal(G.canLeaveProjectStep(cloud({ isNameEmpty: true })), false)
  assert.equal(G.canLeaveProjectStep(local({ isNameEmpty: true })), false)
})

test('a MALFORMED repository never disables Next on a step that cannot show it', () => {
  // The failure this file exists for. Repository is drawn on Configure now; typing garbage
  // there and pressing Back must not strand the user on a Project step where everything looks
  // correct and Next is dead.
  assert.equal(G.canLeaveProjectStep(cloud({ isRepoValid: false })), true,
    'Next is disabled by a field that is one step forward — nothing on screen explains it')
})

test('a broken env paste does not disable Next either — that field is on Configure too', () => {
  assert.equal(G.canLeaveProjectStep(cloud({ envInvalid: true })), true)
})

// ── desktop + local keeps its folder gate, because the folder IS on that step ──────

test('desktop-local still requires a usable git folder before Next', () => {
  assert.equal(G.canLeaveProjectStep(local({ folderReady: false })), false)
  assert.equal(G.canLeaveProjectStep(local()), true)
})

test('the folder is irrelevant to cloud, which never draws the picker', () => {
  assert.equal(G.canLeaveProjectStep(cloud({ folderReady: false })), true)
})

// ── Create answers for the whole form, on the step that holds the last field ──────

test('a malformed repository DOES block Create — on the step that shows it', () => {
  assert.equal(G.canSubmit(cloud({ isRepoValid: false })), false)
  assert.equal(G.canSubmit(cloud()), true)
})

test('a cloud project needs a repository to create: the server refuses one without (e2e #2)', () => {
  // The wizard said "Optional" and the server answered 422 "github_repo is required for cloud
  // projects". Create now answers for it, on the step that draws Repository.
  assert.equal(G.canSubmit(cloud({ isRepoMissing: true })), false)
  assert.equal(G.canLeaveProjectStep(cloud({ isRepoMissing: true })), true,
    'Repository is on Configure; the Project step must not answer for it')
  assert.equal(G.canSubmit(local({ isRepoMissing: false })), true)
})

test('a malformed env paste blocks Create', () => {
  assert.equal(G.canSubmit(cloud({ envInvalid: true })), false)
})

test('Create carries every gate Next carries, and never fewer', () => {
  // A wizard whose last step is easier to pass than an earlier one can be walked to Create in a
  // state no step accepted.
  for (const g of [
    cloud({ isNameEmpty: true }),
    local({ folderReady: false }),
    local({ isNameEmpty: true }),
  ]) {
    assert.equal(G.canSubmit(g), false)
    assert.equal(G.canLeaveProjectStep(g), false)
  }
})

test('desktop-local needs the folder AND a name to create', () => {
  assert.equal(G.canSubmit(local()), true)
  assert.equal(G.canSubmit(local({ folderReady: false })), false)
})

// ── where the field is, asserted on SOURCE ────────────────────────────────────────

test('Repository is drawn in the GitHub section, not a step ahead of Connect GitHub', () => {
  // ASSERTED ON SOURCE TEXT, the `github_consent.test.mjs` precedent, because this repo has no
  // renderer for the TS apps. It does not prove what the browser paints; it catches the
  // regression BY REINSTATEMENT, which is exactly how this arrived: `repoField` sat in
  // `projectStep` (step 2) while Connect GitHub sat in `configureStep` (step 3), so on a
  // first-time connect the picker was one step behind the user and only a returning user ever
  // saw it, so the feature read as missing.
  const src = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
  const project = src.slice(src.indexOf('const projectStep'), src.indexOf('const configureStep'))
  assert.doesNotMatch(project, /\{repoField\}/,
    'Repository is back on the Project step, a step before anything can be connected')
  const github = src.slice(src.indexOf('<GitHubStep'), src.indexOf('</Section>', src.indexOf('<GitHubStep')))
  assert.match(github, /\{repoField\}/,
    'Repository left the GitHub section — connect and pick are one motion or they are neither')
})

test('cloud create asks nothing about rulebook or setup — both are always on (R426)', () => {
  // ASSERTED ON SOURCE, same reason as above. A cloud project always gets its rulebook and may
  // always be set up on its box, so a checkbox there is a question with one right answer.
  const src = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
  const start = src.indexOf('const configureStep')
  const cloudBranch = src.slice(start, src.indexOf(') : (', start))
  assert.doesNotMatch(cloudBranch, /<Checkbox/, 'a checkbox is back on the cloud create step')
  const state = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/state.tsx'), 'utf8')
  assert.match(state, /isCloudFlow \? true : rulebookEnabled/)
})

test('create asks nothing about setup on either plane — it starts from How to run', () => {
  // Real e2e 2026-09-28: a local create still offered "Set up how to run this project … and
  // try them", ON, and it did nothing — setup starts from the How to run chooser now.
  const src = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
  assert.doesNotMatch(src, /Set up how to run this project|setupEnabled/)
  const state = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/state.tsx'), 'utf8')
  assert.doesNotMatch(state, /setSetupEnabled/)
})

// ── "How it runs": the desktop app asks first, and Cloud leaves for the hosted wizard ──

test('a host with a door to the hosted side asks how it runs first; the web does not', () => {
  assert.deepEqual(G.createSteps(true), ['How it runs', 'Project', 'Configure'])
  assert.deepEqual(G.createSteps(false), ['Project', 'Configure'])
  assert.equal(G.MODE_STEP, 'How it runs')
})

test('Next on the mode step: Local advances, Cloud hands the create to the hosted side', () => {
  assert.equal(G.nextAction('How it runs', 'local'), 'advance')
  assert.equal(G.nextAction('How it runs', 'cloud'), 'cloud')
  // Past the mode step nothing leaves: the web's own cloud wizard is every step after it.
  assert.equal(G.nextAction('Project', 'cloud'), 'advance')
  assert.equal(G.nextAction('Project', 'local'), 'advance')
})

test('the wizard is wired to that routing, and the door is the caller\'s', () => {
  const dir = '../src/pages/ProjectsPage/ProjectModal/'
  const index = readFileSync(join(here, dir + 'index.tsx'), 'utf8')
  assert.match(index, /nextAction\(currentStep, executionMode\) === 'cloud'\s*\? chooseCloud\(\)/)
  const state = readFileSync(join(here, dir + 'state.tsx'), 'utf8')
  assert.match(state, /const steps = createSteps\(Boolean\(onCloud\)\)/)
  assert.match(state, /if \(sentence\) setSubmitError\(sentence\); else onClose\(\)/)
})

// ── Configure: the AI is chosen first, then every provider in the one connect list ───────

const L = await loadTs('../src/pages/ProjectsPage/ProjectModal/aiLane.ts')
const STEPS = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
const STATE = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/state.tsx'), 'utf8')
const notice = (over = {}) => L.accessNotice({ harnessId: '', harnessesFailed: false, missing: [], ...over })

test('no AI chosen: Create is held, and the step says what to do', () => {
  // A create with no harness_id is born NULL and the backend reads NULL as `claude` at claim
  // time — a vendor nobody chose. So it is never sent.
  assert.deepEqual(L.laneKinds([]), [])
  assert.equal(G.canSubmit(cloud({ harnessMissing: true })), false)
  assert.equal(G.canSubmit(local({ harnessMissing: true })), false)
  assert.equal(G.canLeaveProjectStep(cloud({ harnessMissing: true })), true,
    'the picker is on Configure; the Project step must not answer for it')
  assert.equal(notice(), 'Choose which AI builds this project.')
  assert.match(STATE, /harnessMissing: !isEditMode && !harnessId/)
})

test('the picker, then the one connect list for a project not yet created, in both flows', () => {
  assert.equal(STEPS.match(/\slabel="Which AI builds this project\?"/g).length, 1, 'one picker, not one per flow')
  const section = STEPS.slice(STEPS.indexOf('const aiAccess'), STEPS.indexOf('const configureStep'))
  assert.ok(section.indexOf('{harnessField}') > 0)
  assert.ok(section.indexOf('{harnessField}') < section.indexOf('<ProviderList'))
  // The draft's own line, and in the app the team's beside it (as Settings › AI providers draws them).
  assert.match(section, /<ProviderList scope=\{\{ local: !isCloudFlow \}\} holders=\{\{ workspace: teamLine\?\.workspace \|\| \(claude\.workspace\?\.name \?\? ''\), list: aiHolders \}\}/)
  assert.match(STEPS, /const aiHolders = \[\.\.\.\(teamLine \? \[teamHolder\(teamLine, TEAM_KEYS_ELSEWHERE\)\] : \[\]\), draftHolder\(draft, !isCloudFlow, aiScope === 'workspace'\)\]/)
  assert.equal(STEPS.slice(STEPS.indexOf('const configureStep')).split('{aiAccess}').length, 3)
})

test('the chosen AI needs the providers its models run on, by registry id', () => {
  assert.deepEqual(L.laneKinds(['anthropic']), ['anthropic'])
  assert.deepEqual(L.laneKinds(['google', 'anthropic']), ['google', 'anthropic'])
  assert.deepEqual(L.laneKinds(['somebody-else']), [], 'a vendor with no credential asks for none')
  // The models' vendors come from the same reading the harness editor uses.
  assert.match(STATE, /harness\.provider \? \[harness\.provider\] : missingProviders\(catalog, harness, \[\]\)/)
})

test('OpenAI chosen: the requirement is its login, and Claude is not mentioned', () => {
  assert.deepEqual(L.missingLanes(['openai'], new Set()), ['openai'])
  assert.deepEqual(L.missingLanes(['openai'], new Set(['anthropic'])), ['openai'], 'a Claude credential does not run OpenAI')
  assert.deepEqual(L.missingLanes(['openai'], new Set(['openai'])), [])
  const missing = notice({ harnessId: 'codex', missing: ['OpenAI'] })
  assert.match(missing, /^OpenAI isn’t connected yet\./)
  assert.doesNotMatch(missing, /Claude/)
  assert.equal(notice({ harnessId: 'codex' }), null)
  assert.match(notice({ harnessId: 'claude_codex', missing: ['Claude', 'OpenAI'] }),
    /^Claude and OpenAI aren’t connected yet\..*connect them in Settings → AI providers\.$/)
  assert.match(STATE, /missingLanes\(aiLanes, connectedProviders\)\.map\(providerLabel\)/)
})

test('the choice itself writes no credential state', () => {
  const choose = STEPS.slice(STEPS.indexOf('onValueChange='), STEPS.indexOf('placeholder="Choose an AI"'))
  assert.doesNotMatch(choose, /conn\.|setConns|claude\./)
})

test('My model is the registry’s, offered beside the AIs', () => {
  assert.equal(L.MY_MODEL, 'endpoint')
  assert.equal(L.MY_MODEL_ITEM.label, 'My model')
})

test('a list that failed to load says so instead of asking for an impossible choice', () => {
  assert.match(notice({ harnessesFailed: true }), /didn’t load/)
  assert.match(STATE, /if \(!isOpen \|\| isEditMode\) return\n\s*let alive = true\n\s*setHarnessesFailed\(false\)/,
    'the list is asked again on every open, or a failed read holds Create for good')
})

test('a cloud create pays for Claude with an API key only; a local one follows the server', () => {
  const src = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/claudeChoice.ts'), 'utf8')
  assert.match(src, /subscriptionUnavailable\(options\) \?\? \(isCloudFlow \? 'cloud' : ''\)/)
  // Ruled out, the option is looked at never and sent never.
  assert.match(src, /const value: Access = unavailable \? 'api_key' : picked \?\? createDefault\(isCloudFlow, held\)/)
})

// ── "My model" holds Create on the step that draws its fields ─────────────────────

test('"My model" chosen with no server answered holds Create, and only Create', () => {
  // The server fields are on Configure, beside Create: a held Create has its reason on screen.
  assert.equal(G.canSubmit(cloud({ serverUnready: true })), false)
  assert.equal(G.canLeaveProjectStep(cloud({ serverUnready: true })), true)
  assert.equal(G.canSubmit(cloud({ serverUnready: false })), true)
})

test('a key the workspace already holds counts as connected: no "isn’t connected yet" for it', () => {
  const v = L.connectedVendors([], false, ['openai', 'subscription', 'anthropic'])
  assert.ok(v.has('openai'))
  assert.ok(!v.has('anthropic') && !v.has('subscription'))
  assert.deepEqual(L.missingLanes(['openai'], v), [])
  assert.deepEqual(L.missingLanes(['openai'], L.connectedVendors([], false, [])), ['openai'])
  assert.ok(L.connectedVendors([], true, []).has('anthropic'))
})
