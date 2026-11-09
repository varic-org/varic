// Knowledge and Rulebook left the rail and became Settings sections, beside ReasoningBank.
// Two things have to stay true for that move not to strand anyone:
//
//   1. `?tab=knowledge` / `?tab=rulebook` REDIRECT to `?tab=settings&section=<same>`. Both
//      left the `Tab` union, so without it the old address falls back to Chat in silence.
//   2. Both are Settings SECTIONS, and neither is still a rail capability — two live doors
//      to one screen is the ambiguity the rail exists to avoid.
//
// EVALUATED, NOT MATCHED: the redirect is lifted out of navigation.ts and RUN (same
// technique as models_tab_route.test.mjs — navigation.ts pulls react-router-dom).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')

const NAV = readFileSync(join(here, '../src/pages/DevToolsPage/navigation.ts'), 'utf8')
const TABS = readFileSync(join(here, '../src/pages/DevToolsPage/tabs.ts'), 'utf8')
const OPTIONS = readFileSync(join(here, '../src/pages/DevToolsPage/SettingsTab/options.ts'), 'utf8')

const functionNamed = (src, name) => {
  const at = src.indexOf(`function ${name}`)
  assert.notEqual(at, -1, `navigation.ts no longer declares ${name}`)
  let i = src.indexOf('{', at)
  let depth = 0
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++
    else if (src[i] === '}' && --depth === 0) break
  }
  return transformSync(src.slice(at, i + 1), { loader: 'ts' }).code
}

const arrayNamed = (src, name) => {
  const at = src.indexOf(`const ${name}`)
  assert.notEqual(at, -1, `no longer declares ${name}`)
  const open = src.indexOf('[', src.indexOf('=', at))
  const close = src.indexOf(']', open)
  return JSON.parse(src.slice(open, close + 1).replace(/'/g, '"'))
}

const memoryTabRedirect = new Function(
  `${functionNamed(NAV, 'memoryTabRedirect')}; return memoryTabRedirect`,
)()
const redirect = (qs) => {
  const out = memoryTabRedirect(new URLSearchParams(qs))
  return out === null ? null : Object.fromEntries(out)
}

for (const tab of ['knowledge', 'rulebook']) {
  test(`?tab=${tab} lands on its Settings section`, () => {
    const next = redirect(`tab=${tab}&project_id=42`)
    assert.ok(next, `?tab=${tab} was not redirected — it falls back to Chat in silence`)
    assert.equal(next.tab, 'settings')
    assert.equal(next.section, tab)
    assert.equal(next.project_id, '42')
  })
}

test('it fires ONLY for the retired tabs', () => {
  assert.equal(redirect('tab=settings&section=knowledge'), null)
  assert.equal(redirect('tab=settings'), null)
  assert.equal(redirect('tab=chat'), null)
  assert.equal(redirect(''), null)
})

test('the navigation effect applies it', () => {
  assert.match(NAV, /memoryTabRedirect\(searchParams\)/)
})

test('both are Settings sections', () => {
  const sections = arrayNamed(OPTIONS, 'SECTIONS')
  assert.ok(sections.includes('knowledge'))
  assert.ok(sections.includes('rulebook'))
})

test('neither is still a rail capability', () => {
  const caps = arrayNamed(TABS, 'CAPABILITIES')
  assert.ok(!caps.includes('knowledge'))
  assert.ok(!caps.includes('rulebook'))
})
