/**
 * A SUBSCRIPTION TO THE DESKTOP SHELL IS TAKEN BACK WHEN ITS COMPONENT LEAVES.
 *
 * THE BUG: the header subscribed to "a newer app version is available" on every mount and
 * never unsubscribed — the bridge handed back nothing to unsubscribe with. The header mounts
 * once per page, so ten navigations left eleven listeners on one channel and Node printed
 * `MaxListenersExceededWarning` into the app's log.
 *
 * The bridge half is `apps/desktop/test/preload.test.js` (every `on*` returns an unsubscribe
 * that removes the handler it added). This is the page's half: whatever it subscribes to, it
 * keeps the unsubscribe and hands it to React as the effect's cleanup.
 *
 * Run: npm test -w apps/frontend
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const src = join(here, '../src')

const sources = dir => readdirSync(dir, { withFileTypes: true }).flatMap(e => (
  e.isDirectory() ? sources(join(dir, e.name))
    : /\.tsx?$/.test(e.name) && !e.name.endsWith('.d.ts') ? [join(dir, e.name)] : []
))

const SUBSCRIBE = /varic[?!]?\.(on[A-Z]\w*)/

test('every subscription to the shell keeps its unsubscribe', () => {
  const calls = sources(src).flatMap(file => readFileSync(file, 'utf8').split('\n')
    .map((line, i) => ({ file, n: i + 1, line }))
    .filter(({ line }) => SUBSCRIBE.test(line) && !line.trim().startsWith('//')))
  assert.ok(calls.length >= 2, 'no subscription found — re-point this gate')
  for (const { file, n, line } of calls) {
    assert.match(line, /^\s*(const \w+ = |return )/, `${file}:${n} drops its unsubscribe: ${line.trim()}`)
  }
})

test('the header returns both of its unsubscribes as effect cleanups', () => {
  const nav = readFileSync(join(here, '../src/design-system/components/Nav.tsx'), 'utf8')
  // An older shell under a newer page hands back something that is not a function, and
  // React calls whatever an effect returns.
  assert.match(nav, /const off = window\.varic\?\.onShellUpdate\?\.\([^\n]*\n[^\n]*\n\s+return typeof off === 'function' \? off : undefined/)
  assert.match(nav, /const off = window\.varic\?\.onUiUpdate\?\.\(applyStaged\)\n\s+return off/)
})

test('the bridge is typed as handing every unsubscribe back', () => {
  const types = readFileSync(join(here, '../src/vite-env.d.ts'), 'utf8')
  const subs = [...types.matchAll(/^\s+(on[A-Z]\w*): (.*)$/gm)]
  assert.ok(subs.length >= 3)
  for (const [, name, type] of subs) assert.match(type, /=> \(\) => void$/, `${name} returns no unsubscribe`)
})
