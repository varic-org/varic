// The key lookup in the app's words (src/utils/keyLookup.ts), and where it is shown: the chat
// composer's team-key note and project Settings › AI.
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
const file = join(mkdtempSync(join(tmpdir(), 'key-lookup-')), 'keyLookup.mjs')
writeFileSync(file, transformSync(read('../src/utils/keyLookup.ts'), { loader: 'ts', format: 'esm' }).code)
const K = await import(file)

test('the team note shows only when the team key is the one acting', () => {
  assert.equal(K.teamNote('team', 'Acme'), "Using Acme's team key through Varic")
  assert.equal(K.teamNote('team', ''), 'Using the team key through Varic')
  for (const source of ['project', 'workspace', undefined]) assert.equal(K.teamNote(source, 'Acme'), '')
})

test('the lookup: local is project, just me, team through Varic, waits; cloud is project, team, waits', () => {
  assert.deepEqual(K.lookupSteps(true, 'Acme'), ['This project (stays on this computer)', 'Just me, on this computer', "Acme's team key, through Varic", 'Waits'])
  assert.deepEqual(K.lookupSteps(false, 'Acme'), ['This project', "Acme's team key", 'Waits'])
})

test('no platform key: nothing names a fallback past the team', () => {
  for (const steps of [K.lookupSteps(true, 'Acme'), K.lookupSteps(false, '')]) {
    assert.equal(steps.at(-1), 'Waits')
    assert.ok(!steps.join(' ').match(/Varic's key|platform|server key|default key/i))
  }
})

test('the composer shows the note beside the model picker, from the server\'s key sources', () => {
  assert.match(read('../src/pages/DevToolsPage/ChatTab/composerModeRow.tsx'), /\{teamKeyNote && <Text[^>]*>\{teamKeyNote\}<\/Text>\}/)
  const models = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(models, /setKeySources\(\{ sources: withTeamServer\(d\.key_sources \?\? \{\}, teamServer\), ws: d\.team_workspace\?\.name \?\? '', linked: !!d\.team_workspace \}\)/)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/index.tsx'), /teamNote\(sendingRow \? keySources\.sources\?\.\[sourceKey\(sendingRow\)\] : undefined, keySources\.ws, sendingRow\?\.source === 'team'\)/)
})

test('project Settings › AI shows the lookup and where the project\'s own key is kept', () => {
  const src = read('../src/pages/DevToolsPage/SettingsTab/ProjectAISection.tsx')
  assert.match(src, /lookupSteps\(isLocal, ws\)/)
  assert.match(src, /Stored on this computer only\. Only this project uses it\. Never sent to the Varic server\./)
  assert.match(src, /aria-label="Where a run looks for a key"/)
})

// Which ways each line offers is behaviour: test/runs_where.test.mjs (a team line offers no sign-in).

test('Settings › This computer reuses the Boxes row, read-only', () => {
  const src = read('../src/pages/DevToolsPage/WorkspaceBoxes/index.tsx')
  assert.match(src, /export function ThisComputerStatus\(\)/)
  const status = src.slice(src.indexOf('export function ThisComputerStatus'), src.indexOf('export default function WorkspaceBoxes'))
  assert.match(status, /<BoxLine key=\{b\.id\} b=\{b\} now=\{now\} \/>/)
  assert.doesNotMatch(status, /Remove|Make default|install/)
})

// Addendum W: the desktop picker groups models by whose key pays — "Just me" or the team's
// through Varic — preselecting nothing; a team model while the server is unreachable is greyed
// out with the reason.
test('the picker\'s key groups: just me, this project, the team through Varic; offline names why', () => {
  const sources = { anthropic: 'workspace', openai: 'team', google: 'project' }
  assert.deepEqual(K.sourceLabels(sources, 'Acme', true), {
    anthropic: { label: 'Just me' }, openai: { label: 'Acme team (through Varic)' }, google: { label: 'This project' },
  })
  assert.deepEqual(K.sourceLabels(sources, 'Acme', false).openai,
    { label: 'Acme team (through Varic)', blocked: 'Needs Acme’s team key — Varic can’t reach your server right now.' })
  assert.deepEqual(K.sourceLabels({}, 'Acme', false), {})
})

// Review 8: on the web there is no just-me step — a `workspace` key there IS the team's.
test('on the web a workspace key is labelled the team\'s, never "Just me"', () => {
  assert.deepEqual(K.sourceLabels({ anthropic: 'workspace', google: 'project' }, 'Acme', true, { hosted: true }), {
    anthropic: { label: 'Acme team' }, google: { label: 'This project' },
  })
  assert.deepEqual(K.sourceLabels({ anthropic: 'workspace' }, '', true, { hosted: true }).anthropic, { label: 'The team' })
  assert.match(read('../src/pages/DevToolsPage/ChatTab/index.tsx'), /hosted: !isAppBackendHost\(\)/)
})

// Review 8: the Claude subscription and the ChatGPT sign-in are just me, on this computer, and
// are not in key_sources: a vendor they cover is not the team's here.
test('on the desktop a vendor this computer holds (a subscription, a sign-in) is just me', () => {
  const sources = { anthropic: 'team', openai: 'team', google: 'team' }
  assert.deepEqual(K.sourceLabels(sources, 'Acme', false, { held: ['anthropic', 'openai'] }), {
    anthropic: { label: 'Just me' }, openai: { label: 'Just me' },
    google: { label: 'Acme team (through Varic)', blocked: 'Needs Acme’s team key — Varic can’t reach your server right now.' },
  })
  assert.deepEqual(K.sourceLabels({}, 'Acme', true, { held: ['anthropic'] }), { anthropic: { label: 'Just me' } })
  assert.deepEqual(K.sourceLabels({ anthropic: 'project' }, 'Acme', true, { held: ['anthropic'] }), { anthropic: { label: 'This project' } })
})

test('no "Mac" in what the app says: Windows and Linux run it too', () => {
  for (const f of ['../src/utils/keyLookup.ts', '../src/pages/DevToolsPage/SettingsTab/ProjectAISection.tsx']) {
    assert.doesNotMatch(read(f), /this Mac/)
  }
})

test('the picker draws the group beside the vendor, and a group\'s reason blocks its rows', () => {
  const list = read('../src/components/ModelPicker/list.tsx')
  assert.match(list, /\{g\.label \? ` · \$\{g\.label\}` : ''\}/)
  const picker = read('../src/components/ModelPicker/index.tsx')
  // Per server for My model (the team's or mine), else per provider.
  assert.match(picker, /const sourceOf = \(m: CatalogModel\) => providerSources\?\.\[sourceKey\(m\)\] \?\? providerSources\?\.\[m\.provider\]/)
  assert.match(picker, /sourceOf\(m\)\?\.blocked \?\? blockedBy\(/)
  const row = read('../src/pages/DevToolsPage/ChatTab/composerModeRow.tsx')
  assert.match(row, /providerSources=\{providerSources\}/)
})

test('the team key counts as connected in the composer, and nothing is preselected', () => {
  assert.deepEqual(K.withTeam(['anthropic'], { openai: 'team', anthropic: 'workspace' }), ['anthropic', 'openai'])
  assert.equal(K.withTeam(null, { openai: 'team' }), null)
  assert.equal(K.withTeam(undefined, { openai: 'team' }), undefined)
  const models = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(models, /validPick\(selectedModel, catalog, \{ connectedProviders: sendable/)
  assert.doesNotMatch(read('../src/utils/keyLookup.ts'), /setSelectedModel/)
})

// R622: after a switch the held providers can answer before the key sources do; a team-paid pick
// read against "no sources yet" looked unconnected and AI Chat dropped it.
test('key sources not answered yet: the composer waits, it never reads them as none', () => {
  assert.equal(K.withTeam(['anthropic'], null), null)
  assert.equal(K.withTeam(undefined, null), undefined)
  const models = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(models, /const NO_SOURCES: KeySources = \{ sources: null, ws: '', linked: false \}/)
  assert.match(models, /setKeySources\(NO_SOURCES\)/)
})

test('each My model row says whose server serves it: the team’s, or Just me', () => {
  // The server's key_sources never name the team's server; the shell's read adds it as the team's.
  const sources = K.withTeamServer({ openai: 'team' }, true)
  assert.deepEqual(sources, { openai: 'team', [K.TEAM_SERVER]: 'team' })
  assert.deepEqual(K.withTeam([], sources), ['openai', 'endpoint'], 'the team’s server is pickable; its key is no provider')
  // Both servers: this computer's rows "Just me", the team's rows the team's.
  const labels = K.sourceLabels(sources, 'Acme', true, { held: ['endpoint'] })
  const mine = { provider: 'endpoint' }, team = { provider: 'endpoint', source: 'team' }
  assert.equal(labels[K.sourceKey(mine)].label, 'Just me')
  assert.equal(labels[K.sourceKey(team)].label, 'Acme team (through Varic)')
  // Offline, the team's rows are blocked, mine are not.
  const off = K.sourceLabels(sources, 'Acme', false, { held: ['endpoint'] })
  assert.ok(off[K.sourceKey(team)].blocked && !off[K.sourceKey(mine)].blocked)
  assert.deepEqual(K.withTeamServer({ endpoint: 'project' }, false), { endpoint: 'project' })
  // The composer's note names what the send spends: nothing of the team's for my server's row.
  assert.equal(K.teamNote(sources[K.sourceKey(mine)], 'Acme', false), '')
  assert.equal(K.teamNote(sources[K.sourceKey(team)], 'Acme', true), "Using Acme's team server through Varic")
  const held = readFileSync(join(here, '../src/components/ConnectProvider/held.ts'), 'utf8')
  assert.doesNotMatch(held.slice(held.indexOf('export function heldProviders'), held.indexOf('export function teamServerHeld')), /teamService/,
    'held providers are the scope’s own: a team server there would read as Just me')
})
