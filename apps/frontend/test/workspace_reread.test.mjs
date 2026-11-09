// A team-pass push or a switch no longer reloads the page (a9dbe37e), and the local workspace
// keeps one id across hosted workspaces, so a read keyed on that id alone would never run again
// (R622). Every such read also depends on the workspace epoch, which the desktop shell's
// `cloud-changed` bumps. The leaf is import-free and EXECUTED; the wiring is source assertions.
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
const file = join(mkdtempSync(join(tmpdir(), 'cloud-epoch-')), 'cloudEpoch.mjs')
writeFileSync(file, transformSync(read('../src/utils/cloudEpoch.ts'), { loader: 'ts', format: 'esm' }).code)
const { cloudEpoch } = await import(file)

test('each cloud-changed bumps the epoch once and tells every subscriber', () => {
  let fire
  const e = cloudEpoch({ onCloudChanged: (cb) => { fire = cb; return () => {} } })
  const told = []
  const off = e.subscribe(() => told.push('a'))
  e.subscribe(() => told.push('b'))
  assert.equal(e.get(), 0)
  fire()
  assert.equal(e.get(), 1)
  assert.deepEqual(told, ['a', 'b'])
  off()
  fire()
  assert.equal(e.get(), 2)
  assert.deepEqual(told, ['a', 'b', 'b'])
})

test('no shell (hosted, the web): the epoch stays 0', () => {
  for (const bridge of [undefined, {}]) assert.equal(cloudEpoch(bridge).get(), 0)
})

const EPOCH_READS = [
  '../src/components/ConnectProvider/target.ts',
  '../src/pages/DevToolsPage/WorkspaceSettings/MyGitHub.tsx',
  '../src/pages/DevToolsPage/ChatTab/modelState.ts',
  '../src/pages/DevToolsPage/AgentsLocalTab/agentModels.ts',
]

test('the workspace reads keyed on the local id read again on a workspace change', () => {
  for (const rel of EPOCH_READS) {
    const src = read(rel)
    assert.match(src, /const epoch = useCloudEpoch\(\)/, rel)
  }
  assert.match(read(EPOCH_READS[0]), /\[enabled, reload, epoch\]/)
  assert.match(read(EPOCH_READS[1]), /\[workspaceId, epoch\]/)
  const chat = read(EPOCH_READS[2])
  assert.equal((chat.match(/\[projectId, workspaceId, epoch, connected\]/g) || []).length, 2, 'the catalog and the held providers, and again after a connect')
})

// The old picker cached held providers for the whole session (`once`): a Claude connected
// elsewhere, or another workspace's team keys, showed until Refresh.
test('the agent picker reads fresh on mount and on a workspace change, never a session cache', () => {
  const src = read(EPOCH_READS[3])
  assert.doesNotMatch(src, /\bonce\(/)
  assert.match(src, /fresh\(key, load\)/)
  assert.match(src, /const key = `choices:[^`]*\$\{epoch\}`/)
})
