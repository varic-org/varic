// The database form's encryption box: off until ticked, the certificate asked only while it
// is, and what is not asked is not saved.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const C = await loadDir(join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog'))

const FIELDS = C.CATALOG_BY_ID.postgres.fields
const asked = values => C.askedFields(FIELDS, values).map(f => f.key)

test('the box starts unticked, for a new row and for one saved before it existed', () => {
  const box = FIELDS.find(f => f.key === 'verify_tls')
  assert.equal(C.isTicked(box, undefined), false)
  assert.equal(C.isTicked(box, 'false'), false)
  assert.equal(C.isTicked(box, 'true'), true)
})

test('every other tick box still starts ticked', () => {
  const others = C.CATALOG.flatMap(e => e.fields).filter(f => f.checkbox && f.key !== 'verify_tls')
  assert.ok(others.length, 'no other tick box left to compare with')
  for (const f of others) assert.equal(C.isTicked(f, undefined), true, f.key)
})

test('the certificate is asked, and so saved, only while the box is ticked', () => {
  const base = ['host', 'port', 'database', 'user', 'password', 'verify_tls']
  assert.deepEqual(asked({}), base)
  assert.deepEqual(asked({ verify_tls: 'false', ca_certificate: 'PEM' }), base)
  assert.deepEqual(asked({ verify_tls: 'true' }), [...base, 'ca_certificate'])
})

test('the certificate is not a secret: it is shown again when the row is edited', () => {
  assert.ok(!FIELDS.find(f => f.key === 'ca_certificate').secret)
})

test('MongoDB’s form has neither', () => {
  const keys = C.CATALOG_BY_ID.mongodb.fields.map(f => f.key)
  assert.ok(!keys.includes('verify_tls') && !keys.includes('ca_certificate'))
})
