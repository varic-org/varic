// What the Agents design needed from the backend, as the UI shows it: a GitHub trigger (a webhook
// naming an event and a repo), Usage's recent runs with who started each and what it came to, and
// Memory's skills with how many runs used them and their sizes.
//
// Run: node --test apps/frontend/test/agents_design_backend_bits.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { fields, mountCard } from '../test-support/trigger_card.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const { triggerBody, triggerValid, cardKind } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerConfig.ts')
const { triggerLabel } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts')
const github = { event: 'pull_request', repo: 'acme/web' }

test('a GitHub trigger saves as a webhook naming its event and repo, and reads as one', () => {
  const body = triggerBody({ kind: 'github', agentId: 3, config: { prompt: '', github, days: ['mon'] }, when: 'time' })
  assert.deepEqual(body, { agent_id: 3, kind: 'webhook', enabled: true, config: { prompt: '', github } })
  const ok = repo => triggerValid({ kind: 'github', agentId: 3, config: { github: { ...github, repo } }, when: 'time', slackReady: false })
  assert.equal(ok('acme/web'), true)
  assert.equal(ok(''), false, 'a repo must be picked')
  assert.equal(ok('acme'), false)
  assert.equal(cardKind({ kind: 'webhook', config: { github } }), 'github')
  assert.equal(cardKind({ kind: 'webhook', config: {} }), 'webhook')
  assert.equal(triggerLabel({ kind: 'webhook', config: { github } }), 'GitHub · pull request opened in acme/web')
  assert.equal(triggerLabel({ kind: 'webhook', config: { github: { event: 'push', repo: 'acme/api' } } }), 'GitHub · push to main in acme/api')
  assert.equal(triggerLabel({ kind: 'webhook', config: {} }), 'Webhook', 'a plain webhook is unchanged')
})

test('the GitHub card adds a webhook for its event and repo; Test it sends a GitHub-shaped body', async () => {
  const made = [], tested = []
  const h = await mountCard({ create: async b => { made.push(b); return { id: 7, agent_name: 'Alpha', ...b, url: 'https://x/hook' } },
    test: async (id, body) => { tested.push([id, body]); return { turn_id: 1 } } }, { kind: 'github' })
  assert.match(text(h.tree), /GitHub/)
  assert.equal(fields(h).props.kind, 'github')
  const add = () => all(h.tree, 'Button').find(b => text(b) === 'Add')
  assert.equal(add().props.disabled, true, 'no repo yet')
  fields(h).props.set({ github })
  h.flush()
  add().props.onClick()
  await h.settle()
  assert.deepEqual(made[0].config, { prompt: '', github })
  assert.equal(made[0].kind, 'webhook')
  assert.match(text(h.tree), /Added: GitHub · pull request opened in acme\/web/)
  all(h.tree, 'Button').find(b => text(b) === 'Test it').props.onClick()
  await h.settle()
  assert.equal(tested[0][1].pull_request.title, 'Fix the login redirect')
  assert.equal(tested[0][1].repository.full_name, 'acme/web')
})

test('the GitHub fields offer its events and the repos its GitHub reaches, the first picked', async () => {
  const { GitHubFields } = await load(`${DIR}Inspector/GitHubFields.tsx`, {
    '../../../../services/agentsLocalService': { agentsLocalService: { githubRepos: async () => ({ connected: true, repos: [{ full_name: 'acme/web' }, { full_name: 'acme/api' }] }) } },
    '../../../../utils/apiError': { extractError: (_e, f) => f },
    '../AgentRepos': { NO_GITHUB_HERE: 'No GitHub.' },
    '../WebhookFields': { webhookReach: () => '' },
    '../agentScope': { scopeKey: () => 'p2' },
    '../triggerPresentation': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts'),
  })
  const sets = []
  const h = mount(GitHubFields, { scope: { project_id: 2 }, config: {}, set: p => sets.push(p), cloud: true })
  await h.settle()
  const [event, repo] = all(h.tree, 'OptionSelect')
  assert.deepEqual(event.props.items.map(i => i.label), ['a pull request opened', 'a label added', 'its review asked for', 'an issue opened', 'a push to main'])
  assert.deepEqual(repo.props.items.map(i => i.value), ['acme/web', 'acme/api'])
  assert.deepEqual(sets.at(-1), { github: { event: 'pull_request', repo: 'acme/web' } })
  assert.match(text(h.tree), /Settings → Webhooks/)
})

const run = (n, more = {}) => ({ turn_id: n, session: 1, source: 'ui', status: 'done', model: 'm', input_tokens: 1, cached_input_tokens: 0,
  output_tokens: 1, cost_usd: 0.012, priced_by: 'catalog', duration_ms: 1, ended_at: '2026-12-14T10:00:00Z', chat_exists: true,
  outcome: `Answer ${n}`, started_by: 'You', ...more })

test('Usage’s recent runs say who started each and what it came to, the five newest', async () => {
  const { RecentRuns } = await load(`${DIR}UsageView/Tables.tsx`, {
    '../AgentRailRow': { StatusDot: () => null },
    '../turnPresentation': { when: () => '10:00' },
  })
  const runs = [run(1, { started_by: 'GitHub PR #482', outcome: 'Failed: npm test exit 1', status: 'failed' }), run(2), run(3), run(4), run(5), run(6)]
  const rows = all(mount(RecentRuns, { runs, onOpen() {} }).tree, 'Button')
  assert.equal(rows.length, 5)
  assert.match(text(rows[0]), /GitHub PR #482Failed: npm test exit 1/)
  assert.doesNotMatch(text(rows[1]), /\bm\b/, 'no model column')
})

test('a skill row says how many runs used it and its size; a notes file its size in KB', async () => {
  const parts = await load(`${DIR}MemoryParts.tsx`)
  const skill = { name: 'deploy', folder: 'deploy', description: 'When shipping', archived: false, pinned: false, path: 'skills/deploy/SKILL.md', text: 'x', used: 3, size: 1229 }
  assert.match(text(mount(parts.SkillRow, { skill, onSave: async () => {} }).tree), /deployUsed 3 times · 1\.2 KB/)
  assert.match(text(mount(parts.SkillRow, { skill: { ...skill, used: 1 }, onSave: async () => {} }).tree), /Used 1 time ·/)
  assert.match(text(mount(parts.FileBox, { title: 'Notes', file: 'MEMORY.md', hint: '', text: 'a'.repeat(512), limit: 2200, onSave: async () => {} }).tree),
    /0\.5 KB of 2\.1 KB/)
})
