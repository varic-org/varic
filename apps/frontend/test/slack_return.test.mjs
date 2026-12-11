// "Add to Slack" comes back to the Integrations tab with ?slack=connected|error[&reason=], and
// the tab says what happened in plain words. The leaf (`utils/slackReturn.ts`) is EXECUTED;
// the tab's use of it is asserted on the source (no component runner here).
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
const outDir = mkdtempSync(join(tmpdir(), 'slack-return-test-'))
const file = join(outDir, 'slackReturn.mjs')
writeFileSync(file, transformSync(read('../src/utils/slackReturn.ts'), { loader: 'ts', format: 'esm' }).code)
const { slackReturnSentence, SLACK_REASONS } = await import(file)

test('a team held by another workspace is named as such, not as a project', () => {
  const said = slackReturnSentence('?tab=integrations&slack=error&reason=team_bound_elsewhere')
  assert.equal(said, 'This Slack workspace is already connected to another Varic workspace. Disconnect it there first, then try again.')
  for (const sentence of Object.values(SLACK_REASONS)) assert.doesNotMatch(sentence, /project/)
})

test('every reason the callback mints has a sentence; an unknown one is never echoed', () => {
  const source = read('../../../services/backend/agentbuilder/api_workflow_slack_oauth.py')
  const minted = [...source.matchAll(/_back\('error', '([a-z_]+)'\)/g)].map(m => m[1])
  assert.ok(minted.includes('team_bound_elsewhere'))
  for (const code of minted) assert.ok(Object.hasOwn(SLACK_REASONS, code), `no sentence for ${code}`)
  assert.equal(slackReturnSentence('?slack=error&reason=<script>'), 'Slack didn’t finish connecting — please try again.')
  assert.equal(slackReturnSentence('?slack=connected'), 'Slack connected · Cloud. Invite @varic to a channel, then mention it there.')
  assert.equal(slackReturnSentence('?tab=integrations'), null)
})

test('the Integrations tab reads the return and clears it', () => {
  const tab = read('../src/pages/DevToolsPage/IntegrationsTab/index.tsx')
  assert.match(tab, /slackReturnSentence\(window\.location\.search\)/)
  assert.match(tab, /searchParams\.delete\('reason'\)/)
})
