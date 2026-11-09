/**
 * The premium seam, frontend half: `@ee` is the community stub when VARIC_EE_PATH is unset,
 * the private checkout's entry when set and present, and a build error when set and absent.
 * Backend half: services/backend/core/tests/test_ee_seam.py.
 *
 * Run: npm test -w apps/frontend
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { ENV, eeEntry } from '../ee.alias.mjs'

const APP = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('unset: the alias is the in-tree community stub', () => {
  assert.equal(eeEntry(APP, {}), resolve(APP, 'src/ee/stub.ts'))
  assert.equal(eeEntry(APP, { [ENV]: '  ' }), resolve(APP, 'src/ee/stub.ts'))
})

test('set and present: the alias is the private entry', () => {
  const root = mkdtempSync(join(tmpdir(), 'varic-ee-'))
  mkdirSync(join(root, 'frontend/src'), { recursive: true })
  writeFileSync(join(root, 'frontend/src/index.ts'), 'export default { edition: "enterprise", routes: [] }\n')
  assert.equal(eeEntry(APP, { [ENV]: root }), join(root, 'frontend/src/index.ts'))
})

test('set and absent: the build fails naming the path', () => {
  const root = mkdtempSync(join(tmpdir(), 'varic-ee-empty-'))
  assert.throws(() => eeEntry(APP, { [ENV]: root }), (e) => e.message.includes(root) && e.message.includes(ENV))
})

test('the stub is an absent capability, and the shell reaches it only through @ee', () => {
  const stub = readFileSync(join(APP, 'src/ee/stub.ts'), 'utf8')
  assert.match(stub, /edition: 'community'/)
  assert.match(stub, /routes: \[\]/)
  const app = readFileSync(join(APP, 'src/App.tsx'), 'utf8')
  assert.match(app, /from '@ee'/)
  assert.doesNotMatch(app, /from '\.\/ee\//, 'App.tsx must import the alias, never the stub directly')
  const vite = readFileSync(join(APP, 'vite.config.js'), 'utf8')
  assert.match(vite, /'@ee': eeEntry\(/)
})
