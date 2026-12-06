// Run: node --test apps/frontend/test/model_picker_gateway_reads.test.mjs
// What a picker READS for a gateway, and when: whose key pays is one read per scope however many
// pickers ask, never another scope's shown as this one's, and a surface that has not said yet
// whether it serves the gateway is "not known", never a warning.
import { beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
globalThis.requestAnimationFrame = fn => setTimeout(fn, 0)
// The page, as far as the picker reaches it: who has the focus, and what listens on the document.
const heard = { focusin: [], pointerdown: [], keydown: [] }
globalThis.document = { getElementById: () => null, activeElement: null,
  addEventListener: (type, fn) => heard[type].push(fn), removeEventListener() {} }
const PICKER = fileURLToPath(new URL('../src/components/ModelPicker/', import.meta.url))
const R = await loadTs('../src/providers/registry.ts')
const rosters = await loadTs('../src/components/runnableRuntimes.ts')
const GW = R.REGISTRY.find(p => p.live_models)
const NAME = GW.label

const calls = []
// Per scope: the key that acts, the models used before, or a read that fails / waits.
let KEYS = {}
let USED = {}
const key = (tail, refused = false) => ({ whose: 'project', tail: `sk-or-…${tail}`, refused })
const api = { providersService: {
  list: async scope => {
    calls.push(['list', scope])
    const k = KEYS[scope.projectId ?? `w${scope.workspaceId}`]
    if (k === undefined) throw new Error('down')
    return { scope: 'project', providers: [{ id: GW.id, label: NAME, methods: ['api_key'], connected: true, key: await k }] }
  },
  used: async (p, scope) => { const u = USED[scope.projectId]; if (!u) throw new Error('down'); return u },
  models: async () => ({ models: [], source: 'live', fetched_at: 'now' }),
} }
const reads = await load(`${PICKER}gatewayReads.ts`, { '../../services/providersService': api })
beforeEach(() => { reads.forgetProviders(); calls.length = 0; KEYS = {}; USED = {} })
const MODS = { './gatewayReads': reads, '../../providers/registry': R, '../runnableRuntimes': rosters,
  '../../services/providersService': api,
  '../../services/devtoolsService': { devtoolsService: { listWorkspaces: async () => [] } },
  '../../utils/activeWorkspace': await loadTs('../src/utils/activeWorkspace.ts') }
const { ModelPicker } = await load(`${PICKER}index.tsx`, MODS)
const { useGateway } = await load(`${PICKER}useGateway.ts`, MODS)
const { GatewayPane } = await load(`${PICKER}GatewayPane.tsx`, { '../../providers/registry': R })

const STORED = `${GW.id}/z-ai/glm-5.3`
const MODELS = [{ id: 'gpt-6-luna', name: 'Luna', provider: 'openai', runtime: 'codex', capabilities: [] }]
const picker = (props = {}) => mount(ModelPicker, { models: MODELS, value: { model: STORED }, onChange() {},
  connectedProviders: ['openai', GW.id], scope: { projectId: 7 }, ...props })
const trigger = tree => [...walk(tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
const gwRow = tree => all(tree, 'ModelRow').find(r => r.props.id.includes('-row-g:'))
const paneOf = tree => all(tree, 'GatewayPane')[0]
const open = async h => { all(h.tree, 'Popover')[0].props.onOpenChange({ open: true }); return h.settle() }
const lists = () => calls.filter(c => c[0] === 'list')

test('five pickers on one scope make one read of whose key pays; another scope makes its own', async () => {
  KEYS = { 7: key('k4Tz'), 8: key('9aQz') }
  const five = [1, 2, 3, 4, 5].map(() => picker())
  for (const h of five) await h.settle()
  assert.deepEqual(lists(), [['list', { projectId: 7 }]])
  await picker({ scope: { projectId: 8 } }).settle()
  assert.equal(lists().length, 2)
})

test('a key connected, replaced, removed or checked is read again: the card says so to every picker', async () => {
  KEYS = { 7: key('k4Tz', true) }
  const before = picker()
  await before.settle()
  assert.match(trigger(before.tree).props['aria-label'], /key refused$/)
  // The card (`HoldersRow`) forgets what was read on each of its acts.
  let forgot = 0
  const SRC = fileURLToPath(new URL('../src/', import.meta.url))
  const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, { '../../providers/registry': R,
    '../ModelPicker/gatewayReads': { forgetProviders: () => { forgot++; reads.forgetProviders() } } })
  const checked = []
  const target = { ready: true, canEdit: true, scope: { projectId: 7 }, reload: async () => [], removeKey: async () => {}, signOut: async () => {},
    held: id => ({ key: id === GW.id, tail: 'k4Tz', plan: false, account: '', server: '' }), check: async id => { checked.push(id) } }
  const holder = { who: 'project', target, personal: false, server: { projectId: 7 }, locked: '', stale: '', unknown: false }
  const card = mount(HoldersRow, { def: R.providerDef(GW.id), methods: ['api_key'], holders: [holder], workspace: 'Acme', onChange() {} })
  all(card.tree, 'Button', /^Check$/)[0].props.onClick()
  await card.settle()
  assert.deepEqual([forgot, checked], [2, [GW.id]], 'before the vendor is asked, and again once it has answered')
  // Replace: the dialog saved a key. It is read again, and asked of its vendor at once.
  all(card.tree, 'Button', /^Replace$/)[0].props.onClick()
  const dialog = [...walk(card.flush())].find(n => n.type?.name === 'ConnectDialog')
  dialog.props.onDone('project')
  await card.settle()
  assert.equal(forgot >= 3, true, 'on the save, and on the check it starts')
  assert.deepEqual(checked, [GW.id, GW.id], 'a key just saved is checked: its line then says what the vendor said')
  all(card.tree, 'Button', /^Remove$/)[0].props.onClick()
  card.flush()
  const before3 = forgot
  ;[...walk(card.tree)].find(n => n.type?.name === 'ConfirmDialog').props.onConfirm()
  await card.settle()
  assert.equal(forgot, before3 + 1)

  KEYS = { 7: key('NEW1') }
  const after = picker()
  await after.settle()
  assert.doesNotMatch(trigger(after.tree).props['aria-label'], /refused/)
})

test('a picker that read while a key was being checked does not keep that answer once the vendor has said', async () => {
  KEYS = { 7: key('k4Tz') }
  const SRC = fileURLToPath(new URL('../src/', import.meta.url))
  const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, { '../../providers/registry': R,
    '../ModelPicker/gatewayReads': reads })
  let said
  const target = { ready: true, canEdit: true, scope: { projectId: 7 }, reload: async () => [], removeKey: async () => {}, signOut: async () => {},
    held: id => ({ key: id === GW.id, tail: 'k4Tz', plan: false, account: '', server: '' }), check: () => new Promise(r => { said = r }) }
  const holder = { who: 'project', target, personal: false, server: { projectId: 7 }, locked: '', stale: '', unknown: false }
  const card = mount(HoldersRow, { def: R.providerDef(GW.id), methods: ['api_key'], holders: [holder], workspace: 'Acme', onChange() {} })
  all(card.tree, 'Button', /^Check$/)[0].props.onClick()
  await card.settle()
  const during = picker() // reads while the vendor is still being asked
  await during.settle()
  assert.doesNotMatch(trigger(during.tree).props['aria-label'], /refused/)
  KEYS = { 7: key('k4Tz', true) } // the vendor refused it
  said(); await card.settle()
  const after = picker()
  await after.settle()
  assert.match(trigger(after.tree).props['aria-label'], /key refused$/)
})

const hook = props => { const p = { value: { model: '' }, open: true, query: '', usable: () => ({ connected: true }), ...props }
  const h = mount(q => useGateway(q), p)
  // Another scope: the props change and the hook renders again.
  return Object.assign(h, { rescope: scope => { p.scope = scope; h.tree.setText(' '); h.flush() } }) }

test('another scope never shows the last one’s key or used-before, while its own are read or when they cannot be', async () => {
  KEYS = { 1: key('AAAA', true) }
  USED = { 1: [{ id: 'anthropic/claude-sonnet-4.5', last_used_at: 'now' }] }
  const h = hook({ scope: { projectId: 1 } })
  await h.settle()
  assert.equal(h.tree.stateOf(GW.id), 'bad')
  assert.equal(h.tree.data(GW.id).used.length, 1)
  h.rescope({ projectId: 2 })
  assert.equal(h.tree.data(GW.id).key, undefined, 'at once, before anything answers')
  assert.equal(h.tree.data(GW.id).used, undefined)
  assert.equal(h.tree.stateOf(GW.id), 'ok')
  await h.settle()
  assert.equal(h.tree.data(GW.id).key, undefined, 'its read failed: no key tail, no "Key refused" of another project’s')
  assert.deepEqual(h.tree.data(GW.id).used, [])
})

test('an answer that lands late, for a scope the picker has left or after it is gone, is dropped', async () => {
  let land
  KEYS = { 1: new Promise(r => { land = r }), 2: key('BBBB') }
  USED = { 1: [], 2: [] }
  const h = hook({ scope: { projectId: 1 } })
  await h.settle()
  h.rescope({ projectId: 2 })
  await h.settle()
  assert.equal(h.tree.data(GW.id).key.tail, 'sk-or-…BBBB')
  land(key('AAAA', true))
  await h.settle()
  assert.equal(h.tree.data(GW.id).key.tail, 'sk-or-…BBBB')
  assert.equal(h.tree.stateOf(GW.id), 'ok')
  h.unmount()
})

test('the surface’s roster not answered yet: a neutral closed button and a row that is not offered, with no warning', async () => {
  KEYS = { 7: key('k4Tz') }
  const unknown = picker({ runnableRuntimes: rosters.chatRuntimes(undefined) })
  await unknown.settle()
  assert.equal(trigger(unknown.tree).props['aria-label'], `Model: glm-5.3 · via ${NAME}`)
  assert.ok(!all(trigger(unknown.tree), 'Text').some(t => t.props.color === 'warning.solid'))
  await open(unknown)
  assert.doesNotMatch(text(gwRow(unknown.tree)), /Not available|Not connected/)
  const pane = mount(GatewayPane, paneOf(unknown.tree).props)
  assert.equal(all(pane.tree, 'Input').length, 0, 'not usable until the surface says')
  assert.doesNotMatch(text(pane.tree), /Not available/)

  // The same for a workflow step's roster; a roster that ANSWERED without the gateway says so.
  assert.equal(rosters.rosterUnserved(rosters.workflowAgentRuntimes(undefined)), true)
  assert.equal(rosters.rosterUnserved(rosters.TICKET_RUN_RUNTIMES), false)
  const answered = picker({ runnableRuntimes: rosters.chatRuntimes(['claude', 'codex', 'pi', 'endpoint']) })
  await answered.settle()
  assert.equal(trigger(answered.tree).props['aria-label'], `Model: glm-5.3 · via ${NAME}, ${NAME} not available here`)
  await open(answered)
  assert.match(text(gwRow(answered.tree)), /Not available here yet/)
  const served = picker({ runnableRuntimes: rosters.chatRuntimes(['claude', GW.id]) })
  await open(served)
  assert.equal(all(mount(GatewayPane, paneOf(served.tree).props).tree, 'Input').length, 1)
})

test('"Project default" on a gateway’s model names it as the closed picker does, with the gateway’s dot', async () => {
  const inherit = { value: '', label: 'Project default', resolvedModelId: `${GW.id}/openai/gpt-4o-mini` }
  const h = picker({ value: { model: '' }, inherit })
  await h.settle()
  const t = trigger(h.tree)
  assert.equal(t.props['aria-label'], `Model: gpt-4o-mini · via ${NAME}, project default`)
  assert.match(text(t), new RegExp(`gpt-4o-mini · via ${NAME}\\(Project default\\)`))
  assert.ok(all(t, 'ProviderDot').some(d => d.props.color === GW.dot))
  await open(h)
  const row = all(h.tree, 'ModelRow').find(r => r.props.id.endsWith('-row-inherit'))
  assert.match(text(row), new RegExp(`Project default✓gpt-4o-mini · via ${NAME}`))
  assert.doesNotMatch(text(row), new RegExp(`${GW.id}/`))
})

test('a connect made from the gateway’s pane comes back to that pane, its model field focused', async () => {
  KEYS = { 7: key('k4Tz') }
  const connect = { canConnect: () => null, connect: async () => true, connectAny: async () => false, test: async () => {} }
  const h = picker({ value: { model: 'gpt-6-luna' }, connectedProviders: ['openai'], connect })
  await open(h)
  gwRow(h.tree).props.onHover(); h.flush()
  all(mount(GatewayPane, paneOf(h.tree).props).tree, 'Button', new RegExp(`^Connect ${NAME}$`))[0].props.onClick()
  // The pointer crosses another row on its way out, and the search still holds words.
  all(h.tree, 'ModelRow')[0].props.onHover()
  h.flush()
  assert.equal(all(h.tree, 'Popover')[0].props.open, false)
  await new Promise(r => setTimeout(r, 5))
  await h.settle()
  const pop = all(h.tree, 'Popover')[0]
  assert.equal(pop.props.open, true)
  assert.equal(paneOf(h.tree).props.row.provider, GW.id, 'on the provider’s pane, not another model’s detail')
  // The field draws once the key is read again: it takes the focus then, and at the popover's own.
  let focused = 0
  const field = { focus: () => { focused++; document.activeElement = field } }
  paneOf(h.tree).props.inputRef.current = field
  assert.equal(pop.props.initialFocusEl(), field)
  paneOf(h.tree).props.setText('')
  h.flush()
  assert.equal(focused, 1)
  // The closing dialog hands the focus back to the button: the field takes it again.
  document.activeElement = null
  heard.focusin.at(-1)()
  assert.equal(focused, 2)
  // Until the person does something: from then on the focus is theirs.
  heard.pointerdown.at(-1)()
  h.flush()
  document.activeElement = null
  paneOf(h.tree).props.setText(' ')
  h.flush()
  assert.equal(focused, 2)
  assert.equal(all(h.tree, 'Popover')[0].props.initialFocusEl(), null, 'the search field again (no element in this runtime)')
})

test('a row is highlighted by the pointer moving over it, never by being drawn under a pointer at rest', async () => {
  const { ModelRow } = await load(`${PICKER}rows.tsx`)
  let hovered = 0
  const row = mount(ModelRow, { id: 'r', selected: false, highlighted: false, onHover: () => { hovered++ }, onPick() {}, children: 'x' }).tree
  assert.equal(row.props.onMouseEnter, undefined, 'a picker reopened under a dialog’s button lands where it was sent')
  row.props.onMouseMove()
  assert.equal(hovered, 1)
})
