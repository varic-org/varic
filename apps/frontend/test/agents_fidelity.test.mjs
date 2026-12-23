// The agent page against its approved mock: the Instructions preview reads as text (no markdown
// marks), the Chats tab counts only real chats (the list's own rows), and the capabilities pane
// collapses to a thin strip that opens it again.
//
// Run: node --test apps/frontend/test/agents_fidelity.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { teamModules } from '../test-support/team_modules.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const S = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/Inspector/summary.ts')
const gateway = await loadTs('../src/components/ModelPicker/gateway.ts')

test('the Instructions preview is plain text: headings, lists, emphasis and code marks read as a sentence', () => {
  const md = 'You write the release notes for **acme/storefront**.\n\n## Each run\n1. Find the commits (`git log <tag>..HEAD`).\n'
    + '2. Group them under **New** and _Fixed_\n\n```sh\ngit tag\n```\n- Never push: ask first\n- See [the guide](https://x.y/z)'
  const out = S.plainText(md)
  assert.equal(out, 'You write the release notes for acme/storefront. Each run: 1. Find the commits (git log <tag>..HEAD). '
    + '2. Group them under New and Fixed. Never push: ask first. See the guide.')
  assert.doesNotMatch(out, /[*#`]/)
  assert.equal(S.plainText('keep snake_case_names and a*b'), 'keep snake_case_names and a*b', 'only emphasis around words is dropped')
  assert.equal(S.plainText(''), '')
})

test('the Chrome extension\u2019s builder says a build starts it, beside a message', () => {
  const builder = { template: 'extension-builder', project_id: 4, proactive: '' }
  assert.equal(S.startsLine(builder, []), 'Starts when someone presses Build in the Chrome extension and when you message it.')
  assert.equal(S.startsLine({ ...builder, template: '' }, []), 'Starts only when you message it.')
})

test('a chat is one someone had: app, CLI, a Slack thread, or a run someone replied to; a trigger’s one-off run is not', async () => {
  const { isChat } = await load(`${DIR}ChatList.tsx`, { '../../../services/agentsLocalService': { agentsLocalService: {} }, ...teamModules() })
  assert.equal(isChat({ source: 'ui', origin: '', turns: 1 }), true)
  assert.equal(isChat({ source: 'cli', origin: '', turns: 1 }), true)
  assert.equal(isChat({ source: 'trigger', origin: 'Slack #eng · alice', turns: 1 }), true)
  assert.equal(isChat({ source: 'trigger', origin: 'webhook', turns: 2 }), true)
  assert.equal(isChat({ source: 'trigger', origin: 'webhook', turns: 1 }), false)
  assert.equal(isChat({ source: 'trigger', origin: 'proactive', turns: 1 }), false)
  assert.equal(isChat({ source: 'trigger', origin: 'Chrome extension build #3', turns: 1, renamed: true }), true, 'a run with a name of its own is a chat')
})

test('the Chats list and its tab count agree: both leave out a trigger’s one-off runs', async () => {
  const rows = [{ session: 1, title: 'hi', source: 'ui', origin: '', turns: 1, status: 'done', answer: 'a', last_at: '2026-12-14T09:00:00Z' },
    { session: 2, title: 'cron', source: 'trigger', origin: 'webhook', turns: 1, status: 'done', answer: 'b', last_at: '2026-12-14T09:00:00Z' }]
  const counts = []
  const { ChatList } = await load(`${DIR}ChatList.tsx`, { '../../../services/agentsLocalService': { agentsLocalService: { sessions: async () => rows } },
    '../../../utils/apiError': { extractError: (_e, f) => f }, ...teamModules() })
  const h = mount(ChatList, { agent: { id: 501, name: 'A', tools: [], model: 'm', provider: 'p' }, blocked: '', triggers: [], onOpen() {}, onStarted() {}, onCount: n => counts.push(n) })
  try {
    await new Promise(r => setTimeout(r, 20))
    await h.settle()
    assert.deepEqual(counts, [1])
    assert.equal([...walk(h.tree)].filter(n => n.props.role === 'group').length, 1)
  } finally { h.unmount?.() }
})

test('collapsed, the pane is a strip: how many triggers are on, read or write, its model; each opens the pane', async () => {
  const { Mini } = await load(`${DIR}Inspector/Mini.tsx`, { '../../../../components/ModelPicker/gateway': gateway,
    '../agentOptions': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/agentOptions.ts') })
  let opened = 0
  const agent = { name: 'R', tools: ['read', 'write', 'edit'], model: 'claude-sonnet-5-5', provider: 'anthropic', proactive: '', proactive_tz: '' }
  const tree = mount(Mini, { agent, triggers: [{ id: 1, kind: 'webhook', enabled: true, config: {} }, { id: 2, kind: 'webhook', enabled: false, config: {} }],
    bot: 'varic', ready: true, onOpen: () => opened++ }).tree
  const tiles = all(tree, 'Tile')
  assert.equal(tiles.length, 3)
  assert.equal(tiles[1].props.label, 'Can edit')
  assert.match(tiles[0].props.label, /^Starts /)
  tiles.forEach(t => t.props.onOpen())
  assert.equal(opened, 3)
})
