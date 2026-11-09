// A HAND-PICKED project must never inherit a run from a link that named a DIFFERENT
// project. `run` rides the projects-list URL beside `twin` so the resolver can map both
// (twinDeepLink.ts) — but when a human picks a card instead (the resolve 404'd and
// `useLocation().search` is untouched by the page's `history.replaceState` cleanup, or the
// pick raced the resolve), `openProjectUrl` forwards the CLOUD run id into the local
// project: DevToolsPage/navigation.ts reads `run` as `runParam`, and WorkflowsTab opens
// local run #42 (a stranger's run) or says "Run #42 could not be opened — it may have been
// deleted." in a project the link never named. This pins what the old CARRIED comment
// promised: a run never enters a project nobody's link pointed at.
//
// Run: node --test apps/frontend/test/deep_link_pick.test.mjs   (fails until fixed)

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'deep-link-pick-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { openProjectUrl } = await load('../src/utils/deepLink.ts', 'deepLink.mjs')

test('a hand-picked project never inherits the cloud run (or the twin) a twin link carried', () => {
  const url = openProjectUrl(3, '?tab=workflows&run=42&twin=33')
  const params = new URLSearchParams(url.slice(url.indexOf('?')))
  assert.equal(params.get('project_id'), '3')
  assert.equal(params.get('tab'), 'workflows')
  // The run was a CLOUD run id for twin 33 — in local project 3 it is either a stranger's
  // local run #42 or a false "may have been deleted" note. It must not travel.
  assert.equal(params.get('run'), null, url)
  // Nor the twin: DevToolsPage has no reader for it, so it can only ever be noise.
  assert.equal(params.get('twin'), null, url)
})
