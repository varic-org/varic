// The connect flow's behaviour the review of #946 pinned: a sign-in abandoned is abandoned in the
// shell too; a sign-in this machine cannot do falls back to the token; a server save in flight
// keeps the dialog; "In use" is the line a run spends; the fallback line reads the cards' own
// holders; a project's My model link lands where its server is; a failed team-server read alone
// locks nothing.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
globalThis.requestAnimationFrame ??= f => f()
globalThis.document ??= { getElementById: () => null }
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const R = await load(`${SRC}providers/registry.ts`)
const ofKind = (tree, k) => [...walk(tree)].filter(n => kind(n) === k)
const NONE = { key: false, tail: '', plan: false, account: '', server: '' }
const target = (held = {}, extra = {}) => ({ ready: true, canEdit: true, scope: { workspaceId: 4 }, reload: async () => [],
  held: id => ({ ...NONE, ...(held[id] ?? {}) }), removeKey: async () => {}, signOut: async () => {}, ...extra })
const line = (who, t, extra = {}) => ({ who, target: t, personal: who !== 'team', server: { workspaceId: 4 }, locked: '', stale: '', unknown: false, ...extra })

const { ConnectDialog } = await load(`${SRC}components/ConnectProvider/ConnectDialog.tsx`, { '../../providers/registry': R })
const planDialog = (lane, more = {}) => mount(ConnectDialog, { def: R.providerDef('anthropic'), workspace: 'Acme', onClose() {}, onDone() {},
  start: { who: 'mine', how: 'subscription', replace: false },
  lines: [{ h: line('mine', target({}, { transport: () => lane })), ways: ['api_key', 'subscription'], server: '' }], ...more })

test('Cancel while a sign-in waits abandons it in the shell', async () => {
  const cleared = []
  let closed = 0
  const lane = { reject: () => null, start: () => new Promise(() => {}), clear: k => cleared.push(k) }
  const h = planDialog(lane, { onClose: () => { closed += 1 } })
  all(h.tree, 'Button').find(b => !/^(Cancel|Back)$/.test(text(b))).props.onClick()
  await h.settle()
  all(h.tree, 'Button', /^Cancel$/)[0].props.onClick()
  assert.deepEqual([cleared, closed], [['anthropic'], 1])
})

test('a sign-in this machine cannot do (Windows) falls back to the token field', async () => {
  const lane = { reject: () => null, start: async () => ({ ok: false, code: 'unsupported', error: 'Run `claude setup-token` and paste the token below.' }) }
  const h = planDialog(lane)
  assert.equal(all(h.tree, 'PasswordInput').length, 0)
  all(h.tree, 'Button').find(b => !/^(Cancel|Back)$/.test(text(b))).props.onClick()
  await h.settle()
  assert.equal(all(h.tree, 'PasswordInput').length, 1, 'the token is pasted instead')
  assert.match(text(h.tree), /paste the token below/)
})

test('a server save in flight keeps the dialog: Cancel waits for it', () => {
  const h = mount(ConnectDialog, { def: R.providerDef('endpoint'), workspace: 'Acme', onClose() {}, onDone() {},
    start: { who: 'mine', how: 'server', replace: false }, lines: [{ h: line('mine', target()), ways: ['server'], server: '' }] })
  ofKind(h.tree, 'ConnectForm')[0].props.onSaving(true)
  const tree = h.flush()
  assert.equal(all(tree, 'Button', /^Cancel$/)[0].props.disabled, true)
})

const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, { '../../providers/registry': R })
const inUse = holders => ofKind(mount(HoldersRow, { def: R.providerDef('openai'), methods: ['api_key'], holders, workspace: 'Acme', onChange() {} }).tree, 'HeldLine')
  .filter(l => l.props.inUse).map(l => l.props.holder.who)

test('"In use" is the line a run spends: the project’s own first; a line it never spends, never', () => {
  const key = target({ openai: { key: true } })
  assert.deepEqual(inUse([line('project', key), line('team', key)]), ['project'])
  assert.deepEqual(inUse([line('mine', key), line('team', key)]), ['mine'])
  assert.deepEqual(inUse([line('project', target()), line('mine', key, { spent: false }), line('team', key)]), [],
    'a cloud project spends no just-me key, and one line held is no choice')
})

test('the fallback line reads the holders it is given, so it says what the cards beside it say', async () => {
  const { WorkspaceFallback } = await load(`${SRC}components/ConnectProvider/WorkspaceFallback.tsx`, { '../../providers/registry': R })
  const say = holders => text(mount(WorkspaceFallback, { isLocal: true, holders, link: false }).tree)
  assert.match(say([line('team', target()), line('mine', target())]), /The workspace has no AI connected yet\./)
  assert.match(say([line('team', target()), line('mine', target({ openai: { key: true } }))]), /OpenAI \(Only me\)/)
})

const KEYS = await load(`${SRC}utils/keyLookup.ts`)

test('a project on the workspace’s AI asked for its server opens the workspace’s My model', async () => {
  const went = []
  const { ProjectAISection } = await load(`${SRC}pages/DevToolsPage/SettingsTab/ProjectAISection.tsx`, {
    'react-router-dom': { useNavigate: () => (to, o) => went.push([to, o]) },
    '../../../services': { devtoolsService: { getProject: async () => ({ ai_source: 'workspace', workspace_name: 'Acme' }) } },
    '../../../components/ConnectProvider/holders': { useWorkspaceHolders: () => ({ holders: [] }) },
    '../../../utils/keyLookup': KEYS,
    '../navigation': { WORKSPACE_MY_MODEL: '/devtools?tab=settings&section=providers&open=endpoint' },
  })
  const h = mount(ProjectAISection, { projectId: 3, isLocal: true, open: 'endpoint' })
  await h.settle()
  assert.deepEqual(went, [['/devtools?tab=settings&section=providers&open=endpoint', { replace: true }]])
  went.length = 0
  const own = await load(`${SRC}pages/DevToolsPage/SettingsTab/ProjectAISection.tsx`, {
    'react-router-dom': { useNavigate: () => (to, o) => went.push([to, o]) },
    '../../../services': { devtoolsService: { getProject: async () => ({ ai_source: 'own' }) } },
    '../../../components/ConnectProvider/holders': { useWorkspaceHolders: () => ({ holders: [] }) },
    '../../../utils/keyLookup': KEYS,
  })
  const mine = mount(own.ProjectAISection, { projectId: 3, isLocal: true, open: 'endpoint' })
  await mine.settle()
  assert.deepEqual(went, [], 'its own server: the card here opens on it')
  assert.equal([...walk(mine.tree)].find(n => n.props?.projectId === 3 && 'open' in n.props).props.open, 'endpoint')
})

test('a team-server read that fails alone keeps the server drawn and locks no team key', async () => {
  let server = { data: { connected: true, host: 'https://llm.acme.com', models: ['q'] }, error: '', at: '', workspace: 9 }
  const { useTeamTarget } = await load(`${SRC}components/ConnectProvider/teamTarget.ts`, {
    '../../services/teamService': { teamService: {
      keys: async () => ({ data: { workspace: 'Acme', can_edit: true, keys: [{ provider: 'openai' }] }, error: '', at: '', workspace: 9 }),
      server: async () => server } },
    '../../services/endpointService': { statusOf: s => s },
    '../../providers/registry': R,
    '../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
  })
  const Probe = ({ id }) => ({ type: 'probe', props: { t: useTeamTarget(id) } })
  const h = mount(Probe, { id: 41 })
  await h.settle()
  server = { data: null, error: 'Your Varic server could not be reached.', at: '', workspace: null }
  await h.tree.props.t.reload()
  const t = h.flush().props.t
  assert.equal(t.offline, '', 'the keys were just read')
  assert.equal(t.canEdit, true)
  assert.equal(t.held('endpoint').server, 'https://llm.acme.com', 'the server last drawn stays')
})

test('the team’s key has Check on the desktop: asked through the shell, its line says what the vendor said', async () => {
  const asked = []
  let offline = ''
  const { useTeamTarget } = await load(`${SRC}components/ConnectProvider/teamTarget.ts`, {
    '../../services/teamService': { teamService: {
      keys: async () => ({ data: { workspace: 'Acme', can_edit: true, keys: [{ provider: 'openai' }] }, error: offline, at: '', workspace: 9 }),
      server: async () => ({ data: null, error: '', at: '', workspace: 9 }),
      checkKey: async (ws, id) => { asked.push([ws, id]); return { ok: false, at: '2026-12-06T10:00:00Z', error: 'Refused' } } } },
    '../../services/endpointService': { statusOf: s => s },
    '../../providers/registry': R,
    '../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
  })
  const Probe = ({ id }) => ({ type: 'probe', props: { t: useTeamTarget(id) } })
  const h = mount(Probe, { id: 42 })
  await h.settle()
  assert.equal(h.tree.props.t.held('openai').check, undefined)
  await h.tree.props.t.check('openai')
  assert.deepEqual(asked, [[9, 'openai']], 'on the hosted workspace the card drew')
  assert.equal(h.flush().props.t.held('openai').check.ok, false)
  // The card draws it as it draws a project's: a Check button, and the vendor's word on the line.
  const row = mount(HoldersRow, { def: R.providerDef('openai'), methods: ['api_key'], workspace: 'Acme', onChange() {},
    holders: [{ who: 'team', target: h.tree.props.t, server: { team: 9 }, locked: '', stale: '', unknown: false }] })
  assert.ok(all(row.tree, 'Button').map(text).includes('Check'))
  assert.equal(ofKind(row.tree, 'HeldLine')[0].props.held.check.ok, false)
  // Offline nothing can be asked: no Check.
  globalThis.setInterval = () => 0 // the offline re-read's timer
  globalThis.clearInterval = () => {}
  offline = 'Your Varic server could not be reached.'
  await h.tree.props.t.reload()
  assert.equal(h.flush().props.t.check, undefined)
})

test('a model two servers list: only the row that runs it is pickable, and only it is ticked', async () => {
  const { ModelPicker } = await load(`${SRC}components/ModelPicker/index.tsx`, { '../../providers/registry': R })
  const row = (source, untested) => ({ id: 'endpoint/q', name: 'q', provider: 'endpoint', runtime: 'endpoint', source,
    capabilities: untested ? ['untested'] : [] })
  // Both passed: this computer's runs it (the order servers are tried), so the team's row is shown, not pickable.
  const h = mount(ModelPicker, { models: [row(undefined, false), row('team', false)], value: { model: 'endpoint/q' }, onChange() {},
    connectedProviders: ['endpoint'] })
  ofKind(h.tree, 'Popover')[0].props.onOpenChange({ open: true })
  const rows = [...walk(h.flush())].filter(n => n.props?.onPick && !n.props.id?.includes('-row-g:'))  // a gateway's one row aside
  assert.deepEqual(rows.map(r => [!!r.props.selected, r.props.title ?? null]),
    [[true, null], [false, 'Runs on the other server that lists it: a model runs on one server.']])
})

test('a model retested with its server down shows "Couldn’t reach it", not the result stored before', async () => {
  let run = null
  const test_ = { run: null, running: false, start: () => {}, clear: () => {} }
  const { ConnectedServer } = await load(`${SRC}components/ConnectProvider/server/ConnectedServer.tsx`, {
    './useEndpointChecks': { useEndpointChecks: () => ({ ...test_, run }) },
    '../../../services/endpointService': { endpointService: { get: async () => ({}) } },
    '../../ModelPicker/shortName': await load(`${SRC}components/ModelPicker/shortName.ts`),
  })
  const props = { view: { kind: 'connected', host: 'h', models: ['q'], embeddingModels: [], toolSupport: '', tokenSet: true },
    checks: { v: 2, models: { q: { verdict: 'ready_with_warnings' } } }, scope: { workspaceId: 4 }, keyNote: '', onChanged() {}, bare: { label: 'x' } }
  const h = mount(ConnectedServer, props)
  const chip = () => [...walk(h.tree)].find(n => n.props?.id === 'q' && 'chip' in n.props).props.chip.label
  assert.equal(chip(), 'Ready, with warnings')
  ;[...walk(h.tree)].find(n => n.props?.id === 'q' && n.props.onTest).props.onTest()
  run = { run_id: 'r', state: 'done', verdict: 'not_ready', rows: [{ id: 'reachable', status: 'failed', title: 'Reachable' }] }
  h.flush()
  assert.equal(chip(), 'Couldn’t reach it')
})
