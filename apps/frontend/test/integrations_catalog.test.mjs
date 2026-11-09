// THE INTEGRATIONS CATALOG CLIENT — one route, one fetch per project, a failure forgotten.
//
// The service is EXECUTED, not grepped: its axios import is swapped for a recorder (the
// github_scope.test.mjs precedent — every API call in this app goes through `./axios`, so
// that is the seam, not global fetch). What is pinned: the path both planes serve, that a
// second ask for the same project dials nothing, that another project dials again, and that
// a rejected fetch is not cached — a picker that remembered one bad answer would stay empty
// for the page's whole life.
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
const outDir = mkdtempSync(join(tmpdir(), 'integrations-catalog-test-'))

const CATALOG = {
  engines: [{ id: 'postgres', name: 'Postgres', default_port: 5432 }],
  presets: [{ id: 'sentry', name: 'Sentry', blurb: 'b', url: 'https://mcp.sentry.dev/mcp',
    address_help: 'a', token_label: 't', token_header: 'Authorization',
    token_prefix: 'Sentry-Bearer ', token_help: 'h', search: 'sentry errors issues' }],
}

/** The recorder standing in for `./axios`; `script.next` is what the next GET answers. */
const HARNESS = `
export const sent = []
export const script = { next: () => Promise.resolve({ data: ${JSON.stringify(CATALOG)} }) }
const api = { get: (url, cfg) => { sent.push({ url, params: (cfg || {}).params }); return script.next(url) } }
`
const src = read('../src/services/integrationsCatalog.ts')
  .replace("import api from './axios'", HARNESS)
  .replace(/^export \* from '\.\/integrationsCatalogTypes'$/m, '')
  .replace(/^import type \{[\s\S]*?\} from '\.\/integrationsCatalogTypes'$/m, '')
const file = join(outDir, 'integrationsCatalog.mjs')
writeFileSync(file, transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { fetchIntegrationsCatalog, sent, script } = await import(file)

test('asks the one path both planes serve, scoped to the project', async () => {
  const got = await fetchIntegrationsCatalog(9)
  assert.deepEqual(got, CATALOG)
  assert.deepEqual(sent, [{ url: '/api/devtools/projects/9/integrations/catalog/', params: undefined }])
})

test('a second ask for the same project dials nothing and hands back the same promise', async () => {
  const before = sent.length
  const a = fetchIntegrationsCatalog(9)
  const b = fetchIntegrationsCatalog(9)
  assert.equal(a, b)
  assert.deepEqual(await b, CATALOG)
  assert.equal(sent.length, before)
})

test('another project is another answer — a cloud project reads the cloud, a local one this machine', async () => {
  const before = sent.length
  await fetchIntegrationsCatalog(1000007)
  assert.equal(sent.length, before + 1)
  assert.equal(sent[sent.length - 1].url, '/api/devtools/projects/1000007/integrations/catalog/')
})

test('the workspace’s page asks the workspace’s path, cached apart from a project', async () => {
  const before = sent.length
  await fetchIntegrationsCatalog({ workspaceId: 9 })
  await fetchIntegrationsCatalog({ workspaceId: 9 })
  assert.equal(sent.length, before + 1)
  assert.equal(sent[sent.length - 1].url, '/api/devtools/workspaces/9/integrations/catalog/')
})

test('a failed fetch is not remembered — the next ask dials again', async () => {
  const good = script.next
  script.next = () => Promise.reject(new Error('boom'))
  await assert.rejects(fetchIntegrationsCatalog(42), /boom/)
  script.next = good
  const before = sent.length
  assert.deepEqual(await fetchIntegrationsCatalog(42), CATALOG)
  assert.equal(sent.length, before + 1)
})

test('the Slack form asks for no team: the server binds the one Slack names for the token', () => {
  const src = read('../src/pages/DevToolsPage/IntegrationsTab/catalog/entries.ts')
  const slack = src.match(/const SLACK_FIELDS: Field\[\] = \[([\s\S]*?)\n\]/)
  assert.ok(slack, 'SLACK_FIELDS found')
  assert.match(slack[1], /key: 'bot_token'/)
  assert.doesNotMatch(slack[1], /team_id/)
})
