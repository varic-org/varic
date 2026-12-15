/**
 * The plugin hook, frontend half: `@plugin` is the in-tree stub when VARIC_PLUGIN_PATH is
 * unset, the plugin checkout's entry when set and present, and a build error when set and
 * absent. Backend half: services/backend/core/tests/test_plugin_seam.py.
 *
 * Run: npm test -w apps/frontend
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { ENV, pluginEntry } from '../plugin.alias.mjs'

const APP = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('unset: the alias is the in-tree stub', () => {
  assert.equal(pluginEntry(APP, {}), resolve(APP, 'src/plugin/stub.ts'))
  assert.equal(pluginEntry(APP, { [ENV]: '  ' }), resolve(APP, 'src/plugin/stub.ts'))
})

test('set and present: the alias is the plugin entry', () => {
  const root = mkdtempSync(join(tmpdir(), 'varic-plugin-'))
  mkdirSync(join(root, 'frontend/src'), { recursive: true })
  writeFileSync(join(root, 'frontend/src/index.ts'), 'export default { loaded: true, routes: [] }\n')
  assert.equal(pluginEntry(APP, { [ENV]: root }), join(root, 'frontend/src/index.ts'))
})

test('set and absent: the build fails naming the path', () => {
  const root = mkdtempSync(join(tmpdir(), 'varic-plugin-empty-'))
  assert.throws(() => pluginEntry(APP, { [ENV]: root }), (e) => e.message.includes(root) && e.message.includes(ENV))
})

test('the stub is an absent capability, and the shell reaches it only through @plugin', () => {
  const stub = readFileSync(join(APP, 'src/plugin/stub.ts'), 'utf8')
  assert.match(stub, /loaded: false/)
  assert.match(stub, /routes: \[\]/)
  const app = readFileSync(join(APP, 'src/App.tsx'), 'utf8')
  assert.match(app, /from '@plugin'/)
  assert.doesNotMatch(app, /from '\.\/plugin\//, 'App.tsx must import the alias, never the stub directly')
  const vite = readFileSync(join(APP, 'vite.config.js'), 'utf8')
  assert.match(vite, /'@plugin': pluginEntry\(/)
})
