// Where an agent runs is the first fact about it: asked first on the desktop app ("Run in the
// cloud" / "Run on this computer"), a fixed fact on the web, a badge on its header and on every
// row of the list. Keys say whose they are, and a sign-in (Claude subscription, ChatGPT sign-in)
// is offered on this computer only — every cloud surface says so instead of hiding it.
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
const NOTE = 'Claude subscription and ChatGPT sign-in work only on this computer — use an API key for the cloud.'
const HELP = 'Signs in this computer only. Never sent to the Varic server or used in the cloud.'
const registry = { '../../../providers/registry': R, '../../providers/registry': R }
const ofKind = (tree, k) => [...walk(tree)].filter(n => kind(n) === k)

test('the sign-in sentence and tag come from the registry', () => {
  assert.equal(R.SIGN_IN_CLOUD_NOTE, NOTE)
  assert.equal(R.SIGN_IN_HELP, HELP)
})

test('a new agent on the desktop app asks first: in the cloud or on this computer, big and plain', async () => {
  const { RunsChoice } = await load(`${DIR}runsWhere.tsx`, registry)
  const picked = []
  const tree = mount(RunsChoice, { workspace: 'Acme', onPick: r => picked.push(r), onCancel() {} }).tree
  assert.equal(tree.props['aria-label'], 'Where does this agent run?')
  const cards = all(tree, 'Button', /^Run /)
  assert.deepEqual(cards.map(c => text(c).startsWith('Run in the cloud') ? 'cloud' : 'computer'), ['cloud', 'computer'])
  assert.match(text(cards[0]), /On Acme’s worker · your team can see and use it/)
  assert.match(text(cards[1]), /Only you · uses this computer’s keys · works offline/)
  cards.forEach(c => c.props.onClick())
  assert.deepEqual(picked, ['cloud', 'computer'])
  assert.doesNotMatch(text(tree), /For the team|Just me/)
})

async function tab(where, more = {}) {
  const { default: AgentsLocalTab } = await load(`${DIR}index.tsx`, {
    ...teamModules(where), ...registry,
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 4, name: 'Acme' }) },
    ...more,
    '../../../services/agentsLocalService': { agentsLocalService: { listAgents: async () => [], health: async () => ({}) }, onBox: () => where !== 'app' },
    '../../../services/agentsTriggerService': { agentsTriggerService: { list: async () => [], fires: async () => [] } },
  })
  const h = mount(AgentsLocalTab, { projectId: 0 })
  await h.settle()
  h.unmount()
  return h.tree
}

test('the app asks where a first agent runs; the web makes cloud agents, with no banner over the page', async () => {
  const app = await tab('app')
  assert.equal(ofKind(app, 'RunsChoice').length, 1)
  assert.equal(ofKind(app, 'AgentList')[0].props.own, 'computer')
  const web = await tab('web')
  assert.equal(ofKind(web, 'RunsChoice').length, 0)
  assert.equal(ofKind(web, 'AgentList')[0].props.own, 'cloud')
  const gallery = ofKind(web, 'TemplateGallery')[0]
  assert.deepEqual([gallery.props.runs, gallery.props.workspace], ['cloud', 'Acme'], 'the gallery’s header says it')
  const src = read('pages/DevToolsPage/AgentsLocalTab/runsWhere.tsx')
  assert.doesNotMatch(src, /RunsFact/, 'the full-width card above the header is gone')
})

test('every row in the list carries where it runs; an empty group says so in one line', async () => {
  const { AgentList } = await load(`${DIR}AgentList.tsx`)
  const base = { selectedId: null, loading: false, connections: false, triggers: false, triggerCount: 0, triggerTotal: 0,
    failed: false, onConnections() {}, onTriggers() {}, onSelect() {}, onNew() {} }
  const agent = { id: 3, name: 'Fixer', instructions: '', working: 0, last_turn: null }
  const app = mount(AgentList, { ...base, agents: [agent], own: 'computer', team: { kind: 'ready', rows: [{ id: 9, name: 'Triage' }], data: null } }).tree
  assert.deepEqual(ofKind(app, 'AgentRailRow').map(r => r.props.runs), ['computer'])
  assert.deepEqual(ofKind(app, 'RunsTag').map(r => r.props.runs), ['cloud'], 'the team’s rows say cloud')
  const empty = mount(AgentList, { ...base, agents: [], own: 'computer', team: { kind: 'ready', rows: [], data: null } }).tree
  assert.match(text(empty), /None yet\. A cloud agent runs on the workspace’s workers/)
  assert.match(text(empty), /None yet\. An agent here is yours alone/)
  const { AgentRailRow } = await load(`${DIR}AgentRailRow.tsx`)
  assert.equal(ofKind(mount(AgentRailRow, { agent, runs: 'cloud', selected: false, onSelect() {} }).tree, 'RunsTag')[0].props.runs, 'cloud')
  const { RunsTag } = await load(`${DIR}runsWhere.tsx`, registry)
  assert.equal(mount(RunsTag, { runs: 'computer' }).tree.props['aria-label'], 'Runs on this computer')
})

test('the header: a chip after the title, one muted line under it; a cloud agent with no box says why there', async () => {
  const boxes = { current: [] }
  const navigated = []
  const { RunsBadge, RunsDetail } = await load(`${DIR}runsWhere.tsx`, { ...registry,
    '../../../services/devtoolsService/boxesApi': { boxesApi: { listBoxes: async () => boxes.current } },
    'react-router-dom': { useNavigate: () => to => navigated.push(to) } })
  const chip = runs => [...walk(mount(RunsBadge, { runs }).tree)].find(n => n.props['aria-label']?.startsWith('Runs '))
  const here = chip('computer')
  assert.equal(text(here), 'Runs on this computer')
  assert.equal(here.props.tone, 'accent')
  const cloud = chip('cloud')
  assert.equal(text(cloud), 'Runs in the cloud')
  assert.equal(cloud.props.tone, 'info')
  // Fixed once made, said by the design system's help — not a focusable span under a tooltip.
  const help = ofKind(mount(RunsBadge, { runs: 'cloud' }).tree, 'HelpPopover')
  assert.equal(help.length, 1)
  assert.match(text(help[0]), /set when it’s made and can’t be changed/)

  const mine = mount(RunsDetail, { runs: 'computer', workspace: 'Acme', workspaceId: 4 })
  await mine.settle()
  assert.equal(text(mine.tree), 'Only you · uses this computer’s keys · works offline')
  const none = mount(RunsDetail, { runs: 'cloud', workspace: 'Acme', workspaceId: 4 })
  await none.settle()
  assert.match(text(none.tree), /^On Acme’s worker · your team can see and use it/)
  all(none.tree, 'Button', /No worker yet — add one in Workers/)[0].props.onClick()
  assert.deepEqual(navigated, ['/devtools?tab=runner'])
  boxes.current = [{ id: 1 }]
  const boxed = mount(RunsDetail, { runs: 'cloud', workspace: 'Acme', workspaceId: 4 })
  await boxed.settle()
  assert.doesNotMatch(text(boxed.tree), /No worker yet/)

  for (const page of ['AgentHome.tsx', 'AgentForm.tsx', 'TemplateGallery/index.tsx', 'TemplateGallery/SetupSheet.tsx']) {
    const src = read(`pages/DevToolsPage/AgentsLocalTab/${page}`)
    assert.match(src, /<RunsBadge runs=\{[^}]+\} \/>/, page)
    assert.match(src, /<RunsDetail runs=/, page)
  }
})

test('a cloud agent is never offered a sign-in, and its form says why', async () => {
  const svc = read('services/agentsLocalService.ts')
  assert.match(svc, /\.filter\(p => !\(onBox\(\) && p\.sign_in\)\)/)
  const form = read('pages/DevToolsPage/AgentsLocalTab/AgentForm.tsx')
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

test('a sign-in is offered as this computer’s only, with its help line; the team is told why it takes a key', async () => {
  const cards = ofKind(dialogAt('anthropic', 'mine', true), 'ChoiceCards')[0].props.items
  const plan = cards.find(c => c.value === 'subscription')
  assert.match(text(plan.title), /Sign in with Claude/)
  assert.match(text(plan.description), /Only on this computer, never for the team\./)
  assert.ok(text(plan.description).includes(HELP))
  assert.match(text(cards.find(c => c.value === 'api_key').title), /Paste an API key/)
  assert.match(text(dialogAt('anthropic', 'team', false, 'api_key')), /works only on this computer, so the team uses an API key\./)
})

test('a connected provider says whose it is', async () => {
  const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, { '../../providers/registry': R })
  const held = { ...target, held: () => ({ key: true, tail: 'abcd', plan: false, account: '', server: '' }) }
  const row = mount(HoldersRow, { def: def('openai'), methods: ['api_key'], holders: [{ ...line('mine', true), target: held }], workspace: 'Acme', onChange() {} }).tree
  assert.deepEqual(ofKind(row, 'HolderBadge').map(b => b.props.who), ['mine'])
})

test('in the app, "Run in the cloud" names the hosted workspace, never this computer’s record of it', async () => {
  const app = await tab('app', {
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 4, name: 'local’s workspace' }) },
    '../../../auth/useCloudAccount': { hasCloudAccount: () => true, useCloudAccount: () => ({ workspace: 'Hosted Co' }) },
  })
  assert.deepEqual(ofKind(app, 'RunsChoice').map(c => c.props.workspace), ['Hosted Co'])
})
