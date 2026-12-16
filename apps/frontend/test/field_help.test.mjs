// "Where do I find this?" — WHICH fields carry a guide, and whether their links are real.
//
// Two answers that are invisible when they are wrong. WHICH fields: D5 scopes Release 1's copy
// to the three integrations with a connector behind them, and every other card must render no
// expander at all — a careful guide for connecting something varic cannot yet use is a careful
// guide to a dead end. THE LINKS: the first draft's URLs were educated guesses and one of them
// 404'd. A guide whose link is dead is worse than no guide — it costs a click to find out, and
// it makes the next guide unbelievable.
//
// The links' liveness is checked by hand and recorded in the PR, not here: a test that hits
// six vendor sites is a test that goes red when GitHub has a bad minute, and a gate that fails
// for reasons the author cannot fix is a gate people learn to ignore.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const CATALOG_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog')
const C = await loadDir(CATALOG_DIR)

const withHelp = []
for (const e of [...C.CATALOG, ...C.IDENTITY_SLOTS]) {
  for (const f of e.fields) if (f.help) withHelp.push(`${e.id ?? e.key}.${f.key}`)
}

test('ONLY the integrations with a connector behind them carry guides', () => {
  // GitHub, Postgres, MongoDB and Claude. Everything else renders no expander at all, which reads as
  // "nothing to say here" rather than as a gap somebody forgot to fill.
  const vendors = [...new Set(withHelp.map(k => k.split('.')[0]))].sort()
  assert.deepEqual(vendors, ['anthropic', 'github', 'mongodb', 'postgres'],
    'a guide was written for an integration with no connector behind it — instructions for '
    + 'connecting something varic cannot yet use are instructions for a dead end')
})

test('around six guides, not one per field', () => {
  assert.ok(withHelp.length >= 4 && withHelp.length <= 8,
    `${withHelp.length} guides: ${withHelp.join(', ')}`)
})

test('every guide is well formed — steps that say something, and a vendor link', () => {
  for (const e of [...C.CATALOG, ...C.IDENTITY_SLOTS]) {
    for (const f of e.fields) {
      if (!f.help) continue
      const at = `${e.id ?? e.key}.${f.key}`
      assert.ok(f.help.steps.length >= 2 && f.help.steps.length <= 5, `${at}: step count`)
      for (const s of f.help.steps) {
        assert.ok(s.trim().length > 20, `${at}: a step says almost nothing: ${s}`)
      }
      assert.match(f.help.docsUrl, /^https:\/\//, `${at}: docsUrl is not an https URL`)
      assert.ok(f.help.docsLabel.trim().length > 6, `${at}: the link has no readable label`)
    }
  }
})

test('every link points at the VENDOR, never at a doc we host', () => {
  // A doc we host is a doc that goes stale on a schedule nobody owns.
  const OURS = /varic\.ai|localhost/
  for (const e of [...C.CATALOG, ...C.IDENTITY_SLOTS]) {
    for (const f of e.fields) {
      if (f.help) assert.doesNotMatch(f.help.docsUrl, OURS, `${e.id ?? e.key}.${f.key}`)
    }
  }
})

test('the GitHub token guide names BOTH token shapes', () => {
  // A classic PAT needs `repo`; a fine-grained one needs Contents + Pull requests and reports
  // no scopes at all — which is why `_github_pat` falls through to a repo probe. A guide that
  // named only one of them sends half of its readers to a token that cannot push.
  const steps = C.IDENTITY_SLOTS.find(s => s.key === 'github')
    .fields.find(f => f.key === 'token').help.steps.join(' ')
  assert.match(steps, /classic/i)
  assert.match(steps, /fine-grained/i)
})

test('the Postgres guide says the thing that actually bites', () => {
  const db = C.CATALOG_BY_ID.postgres
  const host = db.fields.find(f => f.key === 'host').help.steps.join(' ')
  const user = db.fields.find(f => f.key === 'user').help.steps.join(' ')
  assert.match(host, /read replica/i, 'it does not say to point at a replica')
  assert.match(user, /SELECT/, 'it does not say to grant SELECT and nothing else')
})
