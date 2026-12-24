// WHICH STEP EACH BUTTON ANSWERS TO in the create-project wizard.
//
// A step may only be gated on fields it draws: a Next disabled by a field not on screen gives
// no way to learn what to do. Cloud picks its repository on the Repository step.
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

/** A cloud project with a name and a pushable repository picked. */
const cloud = (over = {}) => ({
  isNameEmpty: false,
  isDesktopLocal: false,
  folderReady: false,
  repoReady: true,
  envInvalid: false,
  modelMissing: false,
  serverUnready: false,
  ...over,
})

const local = (over = {}) => cloud({ isDesktopLocal: true, folderReady: true, repoReady: false, ...over })

test('a cloud project picks its repository on a step of its own; a local one has none', () => {
  assert.deepEqual(G.createSteps(false), ['Project', 'Repository', 'Configure'])
  assert.deepEqual(G.createSteps(true), ['Project', 'Configure'])
})

test('a name alone earns Next out of the Project step on cloud', () => {
  assert.equal(G.canLeaveProjectStep(cloud({ repoReady: false })), true,
    'the Project step must not answer for the repository a step forward')
})

test('an empty name still holds Next, in both flows', () => {
  assert.equal(G.canLeaveProjectStep(cloud({ isNameEmpty: true })), false)
  assert.equal(G.canLeaveProjectStep(local({ isNameEmpty: true })), false)
})

test('the Repository step waits for a pick whose push check did not refuse', () => {
  assert.equal(G.canLeaveRepoStep(cloud()), true)
  assert.equal(G.canLeaveRepoStep(cloud({ repoReady: false })), false)
  assert.equal(G.canSubmit(cloud({ repoReady: false })), false)
})

test('a local folder project needs no repository', () => {
  assert.equal(G.canLeaveRepoStep(local()), true)
  assert.equal(G.canSubmit(local()), true)
})

test('a broken env paste holds Create only — that field is on Configure', () => {
  assert.equal(G.canLeaveRepoStep(cloud({ envInvalid: true })), true)
  assert.equal(G.canSubmit(cloud({ envInvalid: true })), false)
})

test('desktop-local still requires a usable git folder before Next', () => {
  assert.equal(G.canLeaveProjectStep(local({ folderReady: false })), false)
  assert.equal(G.canLeaveProjectStep(local()), true)
  assert.equal(G.canLeaveProjectStep(cloud({ folderReady: false })), true)
})

test('Create carries every gate Next carries, and never fewer', () => {
  for (const g of [cloud({ isNameEmpty: true }), cloud({ repoReady: false }), local({ folderReady: false })]) {
    assert.equal(G.canSubmit(g), false)
  }
})

test('the wizard draws the Repository step and sends no GitHub credential', () => {
  const dir = '../src/pages/ProjectsPage/ProjectModal/'
  const steps = readFileSync(join(here, dir + 'steps.tsx'), 'utf8')
  assert.match(steps, /<RepositoryStep r=\{repo\} disabled=\{submitting\} \/>/)
  const state = readFileSync(join(here, dir + 'state.tsx'), 'utf8')
  assert.match(state, /const steps = createSteps\(isDesktopLocal\)/)
  assert.doesNotMatch(state, /githubToken|connectId|linkRepo/)
  const index = readFileSync(join(here, dir + 'index.tsx'), 'utf8')
  assert.match(index, /currentStep === 'Repository' \? repositoryStep/)
  assert.doesNotMatch(index, /editRepoField/, 'Edit project renames only')
})

test('cloud create asks nothing about rulebook or setup — both are always on (R426)', () => {
  const src = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
  const start = src.indexOf('const configureStep')
  const cloudBranch = src.slice(start, src.indexOf(') : (', start))
  assert.doesNotMatch(cloudBranch, /<Checkbox/, 'a checkbox is back on the cloud create step')
  const state = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/state.tsx'), 'utf8')
  assert.match(state, /isCloudFlow \? true : rulebookEnabled/)
})

test('create asks nothing about setup on either plane — it starts from How to run', () => {
  const src = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
  assert.doesNotMatch(src, /Set up how to run this project|setupEnabled/)
  const state = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/state.tsx'), 'utf8')
  assert.doesNotMatch(state, /setSetupEnabled/)
  assert.match(src, /Name the project and pick its folder on this computer\./)
})

const L = await loadTs('../src/pages/ProjectsPage/ProjectModal/aiLane.ts')
const STEPS = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/steps.tsx'), 'utf8')
const STATE = readFileSync(join(here, '../src/pages/ProjectsPage/ProjectModal/state.tsx'), 'utf8')
const notice = (over = {}) => L.accessNotice({ choice: '', listFailed: false, missing: [], ...over })

test('no AI chosen: Create is held, and the step says what to do', () => {
  // A create names its model: none chosen, Create is held.
  assert.deepEqual(L.laneKinds([]), [])
  assert.equal(G.canSubmit(cloud({ modelMissing: true })), false)
  assert.equal(G.canSubmit(local({ modelMissing: true })), false)
  assert.equal(G.canLeaveProjectStep(cloud({ modelMissing: true })), true,
    'the picker is on Configure; the Project step must not answer for it')
  assert.equal(notice(), 'Choose which AI builds this project.')
  assert.match(STATE, /modelMissing: !isEditMode && !chosen/)
})

test('the picker, then the one connect list for a project not yet created, in both flows', () => {
  assert.equal(STEPS.match(/\slabel="Which AI builds this project\?"/g).length, 1, 'one picker, not one per flow')
  const section = STEPS.slice(STEPS.indexOf('const aiAccess'), STEPS.indexOf('const configureStep'))
  assert.ok(section.indexOf('<ModelField') > 0)
  assert.ok(section.indexOf('<ModelField') < section.indexOf('<ProviderList'))
  // The draft's own line alone: a workspace spends its own keys, never another's.
  assert.match(section, /<ProviderList scope=\{\{ local: !isCloudFlow \}\} holders=\{\{ workspace: claude\.workspace\?\.name \?\? '', list: aiHolders \}\}/)
  assert.match(STEPS, /const aiHolders = \[draftHolder\(draft, !isCloudFlow, aiScope === 'workspace'\)\]/)
  assert.doesNotMatch(STEPS, /teamLine|teamHolder|TEAM_KEYS_ELSEWHERE/)
  assert.equal(STEPS.slice(STEPS.indexOf('const configureStep')).split('{aiAccess}').length, 3)
})

test('the chosen AI needs the providers its models run on, by registry id', () => {
  assert.deepEqual(L.laneKinds(['anthropic']), ['anthropic'])
  assert.deepEqual(L.laneKinds(['google', 'anthropic']), ['google', 'anthropic'])
  assert.deepEqual(L.laneKinds(['somebody-else']), [], 'a vendor with no credential asks for none')
  // The chosen provider is the one lane.
  assert.match(STATE, /laneKinds\(aiChoice \? \[aiChoice\] : \[\]\)/)
})

test('OpenAI chosen: the requirement is its login, and Claude is not mentioned', () => {
  assert.deepEqual(L.missingLanes(['openai'], new Set()), ['openai'])
  assert.deepEqual(L.missingLanes(['openai'], new Set(['anthropic'])), ['openai'], 'a Claude credential does not run OpenAI')
  assert.deepEqual(L.missingLanes(['openai'], new Set(['openai'])), [])
  const missing = notice({ choice: 'openai', missing: ['OpenAI'] })
  assert.match(missing, /^OpenAI isn’t connected yet\./)
  assert.doesNotMatch(missing, /Claude/)
  assert.equal(notice({ choice: 'openai' }), null)
  assert.match(notice({ choice: 'openai', missing: ['Claude', 'OpenAI'] }),
    /^Claude and OpenAI aren’t connected yet\..*connect them in Settings → AI providers\.$/)
  assert.match(STATE, /missingLanes\(aiLanes, connectedProviders\)\.map\(providerLabel\)/)
})

test('the choice itself writes no credential state', () => {
  const choose = STEPS.slice(STEPS.indexOf('onValueChange='), STEPS.indexOf('placeholder="Choose an AI"'))
  assert.doesNotMatch(choose, /conn\.|setConns|claude\./)
})

test('My model is the registry’s, offered beside the AIs', () => {
  assert.equal(L.MY_MODEL, 'endpoint')
  assert.deepEqual(L.aiItems(new Set()).at(-1), { value: 'endpoint', label: 'My model', subtext: L.aiItems(new Set()).at(-1).subtext, connected: true })
})

test('a list that failed to load says so instead of asking for an impossible choice', () => {
  assert.match(notice({ choice: 'openai', listFailed: true }), /didn’t load/)
  assert.match(STATE, /if \(!isOpen \|\| isEditMode\) return\n\s*let alive = true\n\s*setCatalogFailed\(false\)/,
    'the list is asked again on every open, or a failed read holds Create for good')
})

test('a team create pays for Claude with an API key only; a personal one follows the server', () => {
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

test('a vendor’s model opens on its balanced row, and Create sends only a model of the chosen provider', () => {
  const rows = [{ id: 'haiku', provider: 'anthropic', tier: 'cheap' }, { id: 'sonnet', provider: 'anthropic', tier: 'mid' },
    { id: 'terra', provider: 'openai', tier: 'best' }]
  assert.equal(L.startingModel(rows, 'anthropic'), 'sonnet')
  assert.equal(L.startingModel(rows, 'openai'), 'terra', 'no balanced row: its first')
  assert.equal(L.startingModel(rows, 'google'), '')
  assert.equal(L.chosenModel('anthropic', '', 'sonnet', rows), 'sonnet')
  assert.equal(L.chosenModel('openai', '', 'sonnet', rows), '', 'another provider’s model is not sent')
  assert.equal(L.chosenModel(L.MY_MODEL, 'qwen3:8b', '', rows), 'endpoint/qwen3:8b')
  assert.equal(L.chosenModel(L.MY_MODEL, '', '', rows), '', 'nothing tested: nothing to send')
})
