// Where an agent runs is its workspace's kind, never the agent's: a personal workspace runs here,
// a team's on its workers. No choice, badge or heading says it; a team agent with no worker says how
// to add one. Keys say whose they are, and a sign-in (Claude subscription, ChatGPT sign-in) is
// offered on this computer only — every team surface says so instead of hiding it.
//
// Run: node --test apps/frontend/test/runs_where.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { teamModules } from '../test-support/team_modules.mjs'

globalThis.window ??= globalThis
globalThis.localStorage ??= { getItem: () => null, setItem() {} }
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const DIR = `${SRC}pages/DevToolsPage/AgentsLocalTab/`
const read = rel => readFileSync(`${SRC}${rel}`, 'utf8')
const R = await load(`${SRC}providers/registry.ts`)
const NOTE = 'Claude subscription and ChatGPT sign-in work only on this computer — your team uses an API key.'
const registry = { '../../../providers/registry': R, '../../providers/registry': R }
const ofKind = (tree, k) => [...walk(tree)].filter(n => kind(n) === k)

test('the sign-in sentence comes from the registry', () => {
  assert.equal(R.SIGN_IN_CLOUD_NOTE, NOTE)
})

async function tab(where, more = {}, act = async () => {}) {
  const { default: AgentsLocalTab } = await load(`${DIR}index.tsx`, {
    ...teamModules(where), ...registry,
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 4, name: 'Acme' }) },
    ...more,
    '../../../services/agentsLocalService': { agentsLocalService: { listAgents: async () => [], health: async () => ({}), providers: async () => [],
      templates: async () => [], sandbox: () => new Promise(() => {}) }, onBox: () => where !== 'app' },
    '../../../services/agentsTriggerService': { agentsTriggerService: { list: async () => [], fires: async () => [] } },
  })
  const h = mount(AgentsLocalTab, { projectId: 0 })
  await h.settle()
  await act(h)
  h.unmount()
  return h.tree
}
const home = h => ofKind(h.tree, 'Home')[0].props

test('the tab lands on Home; New agent and a ready-made agent’s Use go straight to the gallery; nothing asks where it runs', async () => {
  const app = await tab('app')
  assert.equal(ofKind(app, 'Home').length, 1)
  assert.equal(ofKind(app, 'AgentList').length, 0, 'no rail on Home')
  const here = await tab('app', {}, async h => { home(h).onUse('pr-reviewer'); await h.settle() })
  const mine = ofKind(here, 'TemplateGallery')[0]
  assert.equal(mine.props.initial, 'pr-reviewer')
  const web = await tab('web', {}, async h => { home(h).onNew(); await h.settle() })
  const gallery = ofKind(web, 'TemplateGallery')[0]
  assert.equal('runs' in gallery.props, false, 'where it runs is the workspace’s, never the agent’s')
  const asking = await tab('web', { 'react-router-dom': { useNavigate: () => () => {}, useSearchParams: () => [new URLSearchParams('new=team&template=release-notes')] } })
  assert.equal(ofKind(asking, 'TemplateGallery')[0].props.initial, 'release-notes', 'a link to a new agent opens on it')
})

test('the list is one group with no heading and no badge; empty, it says so in one line', async () => {
  const { AgentList } = await load(`${DIR}AgentList.tsx`)
  const base = { agentTriggers: [], selectedId: null, loading: false, connections: false, triggers: false, triggerCount: 0, triggerTotal: 0,
    failed: false, onConnections() {}, onTriggers() {}, onSelect() {}, onNew() {} }
  const agent = { id: 3, name: 'Fixer', instructions: '', working: 0, last_turn: null }
  const one = mount(AgentList, { ...base, agents: [agent] }).tree
  assert.deepEqual(ofKind(one, 'Group').map(g => g.props.title), [undefined])
  assert.equal(ofKind(one, 'AgentRailRow').length, 1)
  assert.doesNotMatch(text(one), /cloud|this computer/i)
  assert.match(text(mount(AgentList, { ...base, agents: [] }).tree), /No agents yet\./)
})

test('a team agent with no worker says how to add one; with a worker, or in a personal workspace, nothing', async () => {
  const boxes = { current: [] }
  const team = { current: true }
  const navigated = []
  const { NoWorker } = await load(`${DIR}NoWorker.tsx`, {
    '../../../services/agentsLocalService': { onBox: () => team.current },
    '../../../services/devtoolsService/boxesApi': { boxesApi: { listBoxes: async () => boxes.current } },
    'react-router-dom': { useNavigate: () => to => navigated.push(to) } })
  const at = async workspaceId => { const h = mount(NoWorker, { workspaceId }); await h.settle(); return h.tree }
  all(await at(4), 'Button', /^No worker yet — add one in Workers$/)[0].props.onClick()
  assert.deepEqual(navigated, ['/devtools?tab=runner'])
  assert.equal(text(await at(null)), '', 'a project’s agent runs on its project’s worker')
  team.current = false
  assert.equal(text(await at(4)), '', 'a personal workspace runs here')
  team.current = true
  boxes.current = [{ id: 1 }]
  assert.equal(text(await at(4)), '')
  for (const page of ['TemplateGallery/index.tsx', 'TemplateGallery/SetupSheet.tsx']) {
    const src = read(`pages/DevToolsPage/AgentsLocalTab/${page}`)
    assert.match(src, /<NoWorker workspaceId=/, page)
    assert.doesNotMatch(src, /cloud|Runs(Badge|Detail)/i, page)
  }
})

test('a cloud agent is never offered a sign-in, and its Model says why', async () => {
  const svc = read('services/agentsLocalService.ts')
  assert.match(svc, /\.filter\(p => !\(onBox\(\) && p\.sign_in\)\)/)
  const form = read('pages/DevToolsPage/AgentsLocalTab/Inspector/ModelSection.tsx')
  assert.match(form, /\{cloud && <Text[^>]*>\{SIGN_IN_CLOUD_NOTE\}<\/Text>\}/)
})

// Settings › AI providers itself (Everyone in <workspace> / Only me on every card) is
// test/ai_providers_one_place.test.mjs.

const def = id => R.providerDef(id)
const target = { held: () => ({}), ready: true, canEdit: true, draft: false, scope: { workspaceId: 4 }, reload: async () => [] }

async function list(view, holders) {
  const { ProviderList } = await load(`${SRC}components/ConnectProvider/ProviderList.tsx`, {
    '../../providers/registry': R, '../../providers/useProviders': { useProviders: () => ({ view }) },
  })
  return mount(ProviderList, { scope: { workspaceId: 4 }, holders: { list: holders, workspace: 'Acme' } }).tree
}
const line = (who, personal) => ({ who, label: who, target, personal, server: { workspaceId: 4 }, locked: '', stale: '', unknown: false })

test('a team or cloud connect list offers no sign-in; this computer’s list does', async () => {
  const team = await list({ scope: 'team', providers: [
    { id: 'anthropic', methods: ['api_key'] }, { id: 'openai', methods: ['api_key'] }, { id: 'endpoint', methods: ['server'] }] }, [line('team', false)])
  for (const row of ofKind(team, 'HoldersRow')) assert.ok(!row.props.methods.some(m => def(row.props.def.id).methods.find(x => x.kind === m).personal))
  const mine = await list({ scope: 'just_me', providers: [
    { id: 'anthropic', methods: ['api_key', 'subscription'] }, { id: 'openai', methods: ['api_key', 'chatgpt'] }] }, [line('mine', true)])
  assert.deepEqual(ofKind(mine, 'HoldersRow').map(r => r.props.methods), [['api_key', 'subscription'], ['api_key', 'chatgpt']])
})

const { ConnectDialog } = await load(`${SRC}components/ConnectProvider/ConnectDialog.tsx`, { '../../providers/registry': R })
const dialogAt = (id, who, personal, how = null) => mount(ConnectDialog, { def: def(id), workspace: 'Acme', onClose() {}, onDone() {},
  start: { who, how, replace: false }, lines: [{ h: line(who, personal), ways: def(id).methods.map(m => m.kind), server: '' }] }).tree

test('a sign-in is offered as this computer’s only, in one plain line; the team is told why it takes a key', async () => {
  const cards = ofKind(dialogAt('anthropic', 'mine', true), 'ChoiceCards')[0].props.items
  const plan = cards.find(c => c.value === 'subscription')
  assert.match(text(plan.title), /Sign in with Claude/)
  assert.equal(plan.description, 'Uses the plan you already pay for. The sign-in stays on this computer.')
  assert.match(text(cards.find(c => c.value === 'api_key').title), /Paste an API key/)
  assert.match(text(dialogAt('anthropic', 'team', false, 'api_key')), /works only on this computer, so the team uses an API key\./)
})

test('a connected provider says whose it is', async () => {
  const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, { '../../providers/registry': R })
  const held = { ...target, held: () => ({ key: true, tail: 'abcd', plan: false, account: '', server: '' }) }
  const row = mount(HoldersRow, { def: def('openai'), methods: ['api_key'], holders: [{ ...line('mine', true), target: held }], workspace: 'Acme', onChange() {} }).tree
  assert.deepEqual(ofKind(row, 'HolderBadge').map(b => b.props.who), ['mine'])
})
