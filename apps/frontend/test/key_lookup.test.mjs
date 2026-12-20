// The key lookup in the app's words (src/utils/keyLookup.ts), and where it is shown: the chat
// composer's model picker and project Settings › AI.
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

test('the lookup: personal is project, just me, waits; team is project, the team key, waits', () => {
  assert.deepEqual(K.lookupSteps(true, 'Acme'), ['This project (stays on this computer)', 'Just me, on this computer', 'Waits'])
  assert.deepEqual(K.lookupSteps(false, 'Acme'), ['This project', "Acme's team key", 'Waits'])
})

test('no platform key: nothing names a fallback past the team', () => {
  for (const steps of [K.lookupSteps(true, 'Acme'), K.lookupSteps(false, '')]) {
    assert.equal(steps.at(-1), 'Waits')
    assert.ok(!steps.join(' ').match(/Varic's key|platform|server key|default key|through Varic/i))
  }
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

test('the picker\'s key groups on the desktop: just me, this project', () => {
  assert.deepEqual(K.sourceLabels({ anthropic: 'workspace', google: 'project' }), {
    anthropic: { label: 'Just me' }, google: { label: 'This project' },
  })
  assert.deepEqual(K.sourceLabels({}), {})
})

test('on the web a workspace key is labelled the team\'s, never "Just me"', () => {
  assert.deepEqual(K.sourceLabels({ anthropic: 'workspace', google: 'project' }, { hosted: true }), {
    anthropic: { label: 'The team' }, google: { label: 'This project' },
  })
  assert.match(read('../src/pages/DevToolsPage/ChatTab/index.tsx'), /hosted: !isAppBackendHost\(\)/)
})

test('on the desktop a vendor this computer holds (a subscription, a sign-in) is just me', () => {
  assert.deepEqual(K.sourceLabels({}, { held: ['anthropic'] }), { anthropic: { label: 'Just me' } })
  assert.deepEqual(K.sourceLabels({ anthropic: 'project' }, { held: ['anthropic'] }), { anthropic: { label: 'This project' } })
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
  assert.match(picker, /const sourceOf = \(m: CatalogModel\) => providerSources\?\.\[m\.provider\]/)
  assert.match(picker, /sourceOf\(m\)\?\.blocked \?\? blockedBy\(/)
  const row = read('../src/pages/DevToolsPage/ChatTab/composerModeRow.tsx')
  assert.match(row, /providerSources=\{providerSources\}/)
})

// R622: after a switch the held providers can answer before the key sources do; a pick read
// against "no sources yet" looked unconnected and AI Chat dropped it.
test('key sources not answered yet: the composer waits, it never reads them as none', () => {
  const models = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(models, /setKeySources\(null\)/)
  assert.match(models, /if \(selectedModel \|\| keySources === null \|\| !answersHere\) return/)
})
