// AI providers in ONE place: Settings › AI providers, a card per provider, each with two lines
// visible with no click — "Everyone in <workspace>" (the team's, typed here and carried to the
// Varic server by the shell) and "Only me" (this computer's). Nothing held asks who uses the
// key; a sign-in is never the team's; Remove asks inline; offline keeps the team's last lines.
//
// Run: node --test apps/frontend/test/ai_providers_one_place.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const R = await load(`${SRC}providers/registry.ts`)
const SHORT = { '../../../components/ModelPicker/shortName': await load(`${SRC}components/ModelPicker/shortName.ts`) }
const def = id => R.providerDef(id)
const ofKind = (tree, k) => [...walk(tree)].filter(n => kind(n) === k)
const mods = { '../../providers/registry': R }
const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, mods)
const { HeldLine, removeAsk } = await load(`${SRC}components/ConnectProvider/holderParts.tsx`, mods)

const NONE = { key: false, tail: '', plan: false, account: '', server: '' }
const target = (held = {}, extra = {}) => ({ ready: true, canEdit: true, scope: { workspaceId: 4 }, reload: async () => [],
  held: id => ({ ...NONE, ...(held[id] ?? {}) }), removeKey: async () => {}, signOut: async () => {}, ...extra })
const holder = (who, t, extra = {}) => ({ who, target: t, personal: who === 'mine',
  server: who === 'team' ? { team: 9 } : { workspaceId: 4 }, locked: '', stale: '', unknown: false, ...extra })
const card = (id, holders, methods, more = {}) => mount(HoldersRow, { def: def(id), methods, holders, workspace: 'Acme', onChange() {}, ...more })
const click = (h, node) => { node.props.onClick(); return h.flush() }
const lines = tree => [...walk(tree)].filter(n => n.props.role === 'listitem')
// The one dialog a card opens (Connect / Add / Replace / Change), mounted as it would render.
const dialog = tree => { const el = ofKind(tree, 'ConnectDialog')[0]; return el && mount(el.type, el.props) }
const buttons = tree => all(tree, 'Button').map(text)

test('nothing held: no card status; both lines read "Not set up", each with its own Add', () => {
  const h = card('anthropic', [holder('team', target()), holder('mine', target())], ['api_key', 'subscription'])
  assert.equal(all(h.tree, 'Chip').length, 0, 'no status on the card: only the lines say')
  const [team, me] = lines(h.tree)
  assert.deepEqual([ofKind(team, 'HeldLine')[0].props.held.key, ofKind(me, 'HeldLine')[0].props.held.key], [false, false])
  assert.deepEqual([buttons(team), buttons(me)], [['Add'], ['Add']])
  const d = dialog(click(h, all(me, 'Button', /^Add$/)[0]))
  assert.equal(d.tree.props['aria-label'], 'Connect Claude')
  assert.equal(all(h.tree, 'Button', /^Cancel$/).length, 0, 'the card holds no Cancel')
  // Only me: a key or the personal sign-in.
  const how = ofKind(d.tree, 'ChoiceCards')[0]
  assert.deepEqual(how.props.items.map(i => i.value), ['api_key', 'subscription'])
  assert.match(text(how.props.items[1].title), /Sign in with Claude/)
  assert.deepEqual(buttons(d.tree), ['Cancel'])
  assert.deepEqual(ofKind(d.tree, 'HolderBadge').map(b => b.props.who), ['mine'])
  assert.ok(all(d.tree, 'Text', /^Stays on this computer\. Teammates never see it\.$/).some(t => t.props.fontSize === '14px'))
  // The dialog can still ask who, when it is opened with nobody chosen: then Back returns there.
  const el = ofKind(h.tree, 'ConnectDialog')[0]
  const ask = mount(el.type, { ...el.props, start: { who: null, how: null, replace: false } })
  const who = ofKind(ask.tree, 'ChoiceCards')[0]
  assert.deepEqual(who.props.items.map(i => [kind(i.title), i.title.props.who, i.description]), [
    ['HolderBadge', 'team', 'Teammates and cloud agents use it. Billed to Acme. Kept encrypted on the Varic server.'],
    ['HolderBadge', 'mine', 'Stays on this computer. Teammates never see it.']])
  who.props.onChange('mine')
  ask.flush()
  assert.deepEqual(buttons(ask.tree), ['Back', 'Cancel'])
  all(ask.tree, 'Button', /^Back$/)[0].props.onClick()
  assert.equal(ofKind(ask.flush(), 'ChoiceCards')[0].props['aria-label'], 'Who uses this Claude key?')
})

test('Everyone never offers a sign-in: the team pastes a key, saved through the team’s own target', async () => {
  const saved = []
  const team = target({}, { transport: () => ({ reject: () => null, save: async (k, v) => { saved.push([k, v]); return { ok: true } } }) })
  let done = 0
  const h = card('openai', [holder('team', team), holder('mine', target())], ['api_key', 'chatgpt'], { onChange() { done += 1 } })
  const d = dialog(click(h, all(lines(h.tree)[0], 'Button', /^Add$/)[0]))
  const tree = d.flush()
  assert.ok(text(tree).includes('ChatGPT sign-in works only on this computer, so the team uses an API key.'))
  assert.equal(ofKind(tree, 'ChoiceCards').length, 0, 'no sign-in choice for the team')
  assert.equal(ofKind(tree, 'ChatGptSignIn').length, 0)
  const input = ofKind(tree, 'PasswordInput')[0]
  assert.equal(input.props.autoFocus, true, 'the field has focus on open')
  input.props.onChange({ target: { value: 'sk-team-key-1234' } })
  ofKind(d.flush(), 'PasswordInput')[0].props.onKeyDown({ key: 'Enter' })
  await d.settle()
  assert.deepEqual(saved, [['openai', 'sk-team-key-1234']], 'Enter submits')
})

test('both held: both lines, each with its own actions; mine is "In use" here', () => {
  const h = card('openai', [holder('team', target({ openai: { key: true } })), holder('mine', target({ openai: { key: true } }))], ['api_key', 'chatgpt'])
  const rows = lines(h.tree)
  assert.deepEqual(rows.map(r => ofKind(r, 'HolderBadge')[0].props.who), ['team', 'mine'], 'each line is labelled by its badge')
  assert.deepEqual(ofKind(h.tree, 'HeldLine').map(l => l.props.inUse), [false, true])
  for (const r of rows) assert.deepEqual(all(r, 'Button').map(text), ['Replace', 'Remove'])
  assert.equal(all(h.tree, 'Chip').length, 0)
})

test('one held: the other holder’s line is still there, with Add; a refused key stays in the dialog', async () => {
  const mine = target({}, { transport: () => ({ reject: () => null, save: async () => ({ ok: false, error: 'OpenAI refused that key.' }) }) })
  const h = card('google', [holder('team', target({ google: { key: true } })), holder('mine', mine)], ['api_key'])
  const rows = lines(h.tree)
  assert.equal(rows.length, 2)
  assert.deepEqual(all(rows[1], 'Button').map(text), ['Add'])
  // Add on a line knows who: straight to the key, no question, no Back.
  const d = dialog(click(h, all(rows[1], 'Button')[0]))
  assert.equal(ofKind(d.tree, 'ChoiceCards').length, 0)
  assert.deepEqual(buttons(d.tree), ['Cancel', 'Save'])
  ofKind(d.tree, 'PasswordInput')[0].props.onChange({ target: { value: 'AIza-bad-key-123' } })
  all(d.flush(), 'Button', /^Save$/)[0].props.onClick()
  await d.settle()
  assert.equal(text([...walk(d.tree)].find(n => n.props.role === 'alert')), 'OpenAI refused that key.')
  assert.equal(ofKind(h.tree, 'ConnectDialog').length, 1, 'still open')
})

test('Remove asks in a centered dialog: the question, what happens next, Cancel and Remove', async () => {
  const removed = []
  const team = target({ openai: { key: true } }, { removeKey: async id => { removed.push(id) } })
  const h = card('openai', [holder('team', team), holder('mine', target())], ['api_key'])
  const tree = click(h, all(lines(h.tree)[0], 'Button', /^Remove$/)[0])
  const ask = ofKind(tree, 'ConfirmDialog')[0]
  assert.deepEqual([ask.props.title, ask.props.consequence, ask.props.action],
    ['Remove the OpenAI key for everyone in Acme?', 'Teammates and cloud agents stop using it.', 'Remove'])
  assert.equal(ask.props.badge.props.who, 'team', 'the confirm says whose, with the same badge')
  const { ConfirmDialog } = await load(`${SRC}components/ConfirmDialog.tsx`, {})
  const shown = mount(ConfirmDialog, ask.props).tree
  assert.equal(shown.props.size, 'sm')
  let cancelled = 0
  mount(ConfirmDialog, { ...ask.props, onCancel: () => { cancelled += 1 } }).tree.props.onOpenChange(false)
  assert.equal(cancelled, 1, 'Esc or the backdrop cancels')
  assert.deepEqual(buttons(shown), ['Cancel', 'Remove'], 'Cancel then the destructive action, in the footer')
  ask.props.onConfirm()
  await h.settle()
  assert.deepEqual(removed, ['openai'])
  assert.equal(ofKind(h.tree, 'ConfirmDialog').length, 0, 'closed once done')
  const mine = removeAsk(def('openai'), holder('mine', target()), 'key', 'Acme', true)
  assert.deepEqual([mine.title, mine.then], ['Remove your OpenAI key from this computer?', 'Runs here will use the team key instead.'])
  assert.equal(removeAsk(def('endpoint'), holder('mine', target()), 'server', 'Acme', false).title, 'Disconnect your model server?')
})

test('offline: the team’s line keeps its last value, "last seen", and its actions are off with why', () => {
  const team = target({ openai: { key: true } }, { canEdit: false })
  const h = card('openai', [holder('team', team, { locked: 'Back online to change team keys.', stale: 'last seen 14:02' }), holder('mine', target())], ['api_key'])
  for (const b of all(lines(h.tree)[0], 'Button')) {
    assert.equal(b.props.disabled, true)
    assert.equal(b.props.title, 'Back online to change team keys.')
  }
  assert.ok(all(lines(h.tree)[1], 'Button', /^Add$/)[0].props.disabled !== true, 'mine still changes offline')
  const line = mount(HeldLine, { def: def('openai'), holder: holder('team', team, { stale: 'last seen 14:02' }), held: { ...NONE, key: true }, inUse: false }).tree
  assert.match(text(line), /API key · last seen 14:02/)
  const unknown = mount(HeldLine, { def: def('openai'), holder: holder('team', team, { unknown: true }), held: NONE, inUse: false }).tree
  assert.equal(text(unknown), 'Unknown while offline')
})

test('My model: each holder’s server, its models and Test, opened in place', () => {
  const st = (host, models, pass) => ({ connected: true, host, models, checks: { models: Object.fromEntries(pass.map(m => [m, { verdict: 'ready' }])) } })
  const team = target({ endpoint: { server: 'https://llm.acme.com' } }, { serverStatus: st('https://llm.acme.com', ['a', 'b', 'c'], ['a', 'b']) })
  const mine = target({ endpoint: { server: 'http://gpu-01:8000' } }, { serverStatus: st('http://gpu-01:8000', ['q'], ['q']) })
  const h = card('endpoint', [holder('team', team), holder('mine', mine)], ['server'], { open: true })
  assert.equal(all(h.tree, 'Chip').length, 0, 'no card status: each line says its own')
  const servers = ofKind(h.tree, 'ConnectedServer')
  assert.deepEqual(servers.map(s => s.props.bare.label), ['Everyone in Acme · llm.acme.com', 'Only me · this computer · gpu-01:8000'], 'worded as the badge words it')
  assert.deepEqual(servers.map(s => s.props.scope), [{ team: 9 }, { workspaceId: 4 }])
  assert.ok(text(h.tree).includes('Only models that pass can be picked in AI Chat, agents and workflows.'))
  for (const r of lines(h.tree)) assert.deepEqual(all(r, 'Button').map(text), ['Change', 'Disconnect'])
  assert.deepEqual(ofKind(h.tree, 'HeldLine').map(l => l.props.inUse), [false, true], 'mine serves (1 pass): in use here')
  // Mine connected but nothing on it passed: it serves nothing here, so the team's is in use.
  const idle = target({ endpoint: { server: 'http://gpu-01:8000' } }, { serverStatus: st('http://gpu-01:8000', ['q'], []) })
  const h2 = card('endpoint', [holder('team', team), holder('mine', idle)], ['server'])
  assert.deepEqual(ofKind(h2.tree, 'HeldLine').map(l => l.props.inUse), [true, false])
  const line = mount(HeldLine, { def: def('endpoint'), holder: holder('team', team), held: { ...NONE, server: 'https://llm.acme.com' }, inUse: false }).tree
  assert.match(text(line), /https:\/\/llm\.acme\.com · 3 models · 2 pass/)
})

test('a team server is connected through the team’s scope, in the dialog with no second Cancel', () => {
  const h = card('endpoint', [holder('team', target()), holder('mine', target())], ['server'])
  const d = dialog(click(h, all(lines(h.tree)[0], 'Button', /^Connect$/)[0]))
  const form = ofKind(d.flush(), 'ConnectForm')[0]
  assert.deepEqual(form.props.scope, { team: 9 })
  assert.match(form.props.urlPlaceholder, /^https:\/\//)
  assert.equal(form.props.onCancel, undefined, 'the form draws no Cancel of its own')
  assert.deepEqual(buttons(d.tree), ['Cancel'])
})

// ── the page ──────────────────────────────────────────────────────────────────

async function page(app, { teamHeld = {}, mineHeld = {}, team = {}, account = null, localName = 'Acme' } = {}) {
  const local = target(mineHeld)
  const isHeld = h => h.key || h.plan || !!h.server
  const holders = await load(`${SRC}components/ConnectProvider/holders.ts`, {
    './target': { useSavedTarget: () => local, isHeld },
    './teamTarget': { useTeamTarget: id => (id === null ? null
      : { ...target(teamHeld), workspace: 'Acme', offline: '', at: '', known: true, hosted: 9, ...team }) },
    '../../auth/useCloudAccount': { useCloudAccount: () => account },
  })
  const { WorkspaceProviders } = await load(`${SRC}pages/DevToolsPage/WorkspaceSettings/WorkspaceProviders.tsx`, {
    '../../../providers/registry': R,
    '../../../components/ConnectProvider': { ProviderList: function ProviderList() { return null } },
    '../../../components/ConnectProvider/holders': holders,
    '../../../components/ConnectProvider/target': { isHeld },
  })
  return mount(WorkspaceProviders, { workspaceId: 4, workspaceName: localName, app }).tree
}

test('the app’s page: both holders, the explainer, and "nothing connected" when nothing is', async () => {
  const tree = await page(true)
  const list = ofKind(tree, 'ProviderList')[0]
  assert.deepEqual(list.props.holders.list.map(h => h.who), ['team', 'mine'])
  assert.match(text(tree), /Everyone in Acme/)
  assert.deepEqual(list.props.holders.list[0].server, { team: 9 }, 'the team’s server goes through the shell, named by the workspace drawn')
  assert.match(text(tree), /one key the whole team and its cloud agents use, billed to Acme\./)
  assert.match(text(tree), /When both exist, yours is used on this computer\./)
  assert.match(text(tree), /Nothing connected yet\. AI Chat and agents can’t run until you connect one provider\./)
  const held = await page(true, { teamHeld: { openai: { key: true } } })
  assert.doesNotMatch(text(held), /Nothing connected yet/)
})

test('offline: a banner says the team’s keys are as last seen, never a blank list', async () => {
  const tree = await page(true, { teamHeld: { openai: { key: true } }, team: { offline: 'Your Varic server could not be reached.', at: '2026-10-23T14:02:00Z' } })
  assert.match(text(tree), /You’re offline\. Team keys show as last seen at .+ and can’t be changed until you’re back\./)
  const team = ofKind(tree, 'ProviderList')[0].props.holders.list[0]
  assert.equal(team.locked, 'Back online to change team keys.')
  assert.match(team.stale, /^last seen /)
  assert.equal(team.unknown, false)
})

test('the web: the team’s line only, and where Only-me keys live', async () => {
  const tree = await page(false)
  assert.deepEqual(ofKind(tree, 'ProviderList')[0].props.holders.list.map(h => [h.who, h.personal]), [['team', false]])
  assert.match(text(tree), /Only-me keys and sign-ins live in the Varic desktop app\./)
})

test('Settings › AI providers is the one place: no Models tab, the cards on the first section', async () => {
  const tabs = await (await import('../test-support/ts_bundle.mjs')).loadTs('../src/pages/DevToolsPage/tabs.ts')
  assert.ok(!tabs.tabsFor(null).includes('models') && !tabs.tabsFor(3).includes('models'))
  const { default: WorkspaceSettings } = await load(`${SRC}pages/DevToolsPage/WorkspaceSettings/index.tsx`, {
    'react-router-dom': { useSearchParams: () => [new URLSearchParams('open=endpoint')] },
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 4, name: 'Acme' }) },
    '../../../hooks/useTeamRows': { hostWhere: () => 'app' },
    '../../../utils/teamRows': { groupsFor: () => ({ mine: true, mineLink: false }), MINE_PATH: { keys: '' } },
    '../../../services': { devtoolsService: { getNaming: () => new Promise(() => {}) } },
  })
  const tree = mount(WorkspaceSettings, {}).tree
  const cards = ofKind(tree, 'WorkspaceProviders')
  assert.equal(cards.length, 1, 'AI providers is the section it opens on')
  assert.deepEqual([cards[0].props.app, cards[0].props.open], [true, 'endpoint'])
  assert.doesNotMatch(text(tree), /Add a team key|Team keys|My keys on this computer/)
  // A project's server opens in place, on its card, never on another page.
  const proj = target({ endpoint: { server: 'https://x' } }, { scope: { projectId: 3 }, serverStatus: { connected: true, host: 'https://x', models: [], checks: {} } })
  const row = card('endpoint', [{ who: 'project', target: proj, personal: true, server: 3, locked: '', stale: '', unknown: false }],
    ['server'], { open: true }).tree
  assert.deepEqual(all(row, 'Button').map(b => b.props['aria-label']).filter(l => /models/.test(l ?? '')), ['Hide My model models'], 'opened in place')
})

test('a holder that could not be read says so on its own lines; the other keeps rendering', async () => {
  const retried = []
  const broken = target({}, { error: 'Couldn’t read the AI accounts here.', reload: async () => { retried.push(1); return [] } })
  const h = card('openai', [holder('team', target({ openai: { key: true } })), holder('mine', broken)], ['api_key'])
  const [team, mine] = lines(h.tree)
  assert.deepEqual(all(team, 'Button').map(text), ['Replace', 'Remove'], 'the team line is untouched')
  assert.deepEqual(all(mine, 'Button').map(text), ['Try again'])
  all(mine, 'Button')[0].props.onClick()
  assert.equal(retried.length, 1)
  const line = mount(HeldLine, { def: def('openai'), holder: holder('mine', broken), held: NONE, inUse: false }).tree
  assert.equal(line.props.role, 'alert')
  assert.equal(text(line), 'Couldn’t read the AI accounts here.')
  // Nothing else held: the failed holder's line still shows, never a blank card.
  const alone = card('google', [holder('team', target()), holder('mine', broken)], ['api_key'])
  assert.equal(lines(alone.tree).length, 2)
  // And the list itself never swaps every card for the error.
  const { ProviderList } = await load(`${SRC}components/ConnectProvider/ProviderList.tsx`, {
    '../../providers/registry': R, '../../providers/useProviders': { useProviders: () => ({ view: { scope: 'just_me', providers: [{ id: 'openai', methods: ['api_key'] }] } }) },
  })
  const list = mount(ProviderList, { scope: { workspaceId: 4 }, target: broken, holders: { list: [holder('team', target()), holder('mine', broken)], workspace: 'Acme' } }).tree
  assert.equal(ofKind(list, 'HoldersRow').length, 1)
  assert.equal([...walk(list)].filter(n => n.props.role === 'alert').length, 0)
})

test('no wrong frame: before the first read nothing says "Not set up", and the name is never this computer’s', async () => {
  // Still reading: that line holds a placeholder and offers nothing to press.
  const pending = target({}, { ready: false })
  const h = card('anthropic', [holder('team', pending), holder('mine', target())], ['api_key', 'subscription'])
  assert.equal(all(h.tree, 'Chip').length, 0)
  assert.deepEqual(buttons(lines(h.tree)[0]), [])
  const wait = mount(HeldLine, { def: def('anthropic'), holder: holder('team', pending), held: NONE, inUse: false }).tree
  assert.equal(kind(wait), 'Skeleton', 'a placeholder, never "Not set up"')
  // Offline with nothing kept: "Unknown while offline", not "Not set up".
  const off = card('anthropic', [holder('team', target(), { unknown: true }), holder('mine', target())], ['api_key'])
  assert.deepEqual(buttons(lines(off.tree)[0]), [])
  // The team's name unknown yet: a placeholder line, never "local's workspace".
  const unnamed = await page(true, { team: { workspace: '' }, localName: 'local’s workspace' })
  assert.doesNotMatch(text(unnamed), /local’s workspace/)
  assert.equal(ofKind(unnamed, 'Skeleton').length, 1)
  const named = await page(true, { team: { workspace: '' }, account: { workspace: 'Acme' }, localName: 'local’s workspace' })
  assert.match(text(named), /billed to Acme\./)
})

test('the team’s read is kept for the session and asked again until the server is back', async () => {
  const answers = [{ data: { workspace: 'Acme', can_edit: true, keys: [{ provider: 'openai' }] }, error: '', at: '' }]
  const asked = []
  const timers = []
  globalThis.setInterval = (fn, ms) => { timers.push({ fn, ms }); return timers.length }
  globalThis.clearInterval = () => {}
  const { useTeamTarget } = await load(`${SRC}components/ConnectProvider/teamTarget.ts`, {
    '../../services/teamService': { teamService: {
      keys: async () => { asked.push('keys'); return answers.at(-1) },
      server: async () => ({ data: null, error: answers.at(-1).error, at: answers.at(-1).at }),
    } },
    '../../services/endpointService': { statusOf: s => s },
    '../../providers/registry': R,
    '../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
  })
  const Probe = ({ id }) => ({ type: 'probe', props: { t: useTeamTarget(id) } })
  answers.push({ data: { workspace: 'Acme', can_edit: true, keys: [{ provider: 'openai' }] }, error: 'Your Varic server could not be reached.', at: '2026-10-23T14:02:00Z' })
  const first = mount(Probe, { id: 4 })
  assert.equal(first.tree.props.t.ready, false)
  await first.settle()
  assert.equal(first.tree.props.t.offline, 'Your Varic server could not be reached.')
  assert.ok(timers.some(t => t.ms === 30_000), 'offline: asked again on a timer')
  answers.push({ data: { workspace: 'Acme', can_edit: true, keys: [{ provider: 'openai' }] }, error: '', at: '' })
  timers.find(t => t.ms === 30_000).fn()
  await first.settle()
  assert.equal(first.tree.props.t.offline, '', 'back by itself, no revisit')
  // Opened again this session: drawn at once from the last read, no wrong frame.
  const again = mount(Probe, { id: 4 })
  assert.equal(again.tree.props.t.ready, true)
  assert.equal(again.tree.props.t.held('openai').key, true)
})

test('a project’s own keys use the same card: one line, "This project", no ask, Check and Runs use', async () => {
  const set = []
  const proj = target({ anthropic: { key: true, plan: true } }, { scope: { projectId: 3 }, check: async () => {},
    modelAccess: { value: 'subscription', set: async v => { set.push(v) } } })
  const h = card('anthropic', [{ who: 'project', target: proj, personal: true, server: 3, locked: '', stale: '', unknown: false }],
    ['api_key', 'subscription'], { usedBy: 'AI Chat' })
  assert.deepEqual(lines(h.tree).map(r => ofKind(r, 'HolderBadge')[0].props.who), ['project'])
  assert.deepEqual(all(lines(h.tree)[0], 'Button').map(text), ['Check', 'Replace', 'Remove', 'Sign out'])
  ofKind(h.tree, 'SegmentedControl')[0].props.onChange('api_key')
  assert.deepEqual(set, ['api_key'])
  assert.match(text(h.tree), /Used by AI Chat/)
  const none = card('openai', [{ who: 'project', target: target({}, { scope: { projectId: 3 } }), personal: true, server: 3, locked: '', stale: '', unknown: false }], ['api_key'])
  const d = dialog(click(none, all(lines(none.tree)[0], 'Button', /^Add$/)[0]))
  assert.equal(ofKind(d.tree, 'ChoiceCards').length, 0, 'one holder: nobody to ask about')
  assert.match(text(d.tree), /Only this project uses it\./)
  assert.deepEqual(ofKind(d.tree, 'HolderBadge').map(b => b.props.who), ['project'])
  // Project › Settings › AI draws THIS card: one "This project" line on the project's target.
  const proj3 = target({}, { scope: { projectId: 3 } })
  const { default: AIProviders } = await load(`${SRC}pages/DevToolsPage/AIProviders/index.tsx`, {
    '../../../components/ConnectProvider': { useSavedTarget: () => proj3, ProviderList: function ProviderList() { return null } },
    '../../../components/ConnectProvider/holders': await load(`${SRC}components/ConnectProvider/holders.ts`),
    '../../../services': { devtoolsService: { getProject: () => new Promise(() => {}), listHarnesses: () => new Promise(() => {}) } },
    '../../../services/agentsLocalService': { onBox: () => true, agentsLocalService: {} },
    '../../../providers/registry': R,
  })
  const list = ofKind(mount(AIProviders, { projectId: 3, open: 'endpoint' }).tree, 'ProviderList')[0]
  assert.deepEqual(list.props.holders.list.map(h => [h.who, h.server, h.target === proj3]), [['project', 3, true]])
  assert.equal(list.props.open, 'endpoint')
})

test('copy: the team’s key says who uses it; Change starts from the server’s address', () => {
  const h = card('openai', [holder('team', target({ openai: { key: true } })), holder('mine', target())], ['api_key'])
  const d = dialog(click(h, all(lines(h.tree)[0], 'Button', /^Replace$/)[0]))
  assert.equal(d.tree.props['aria-label'], 'Replace the OpenAI key')
  assert.match(text(d.tree), /Teammates and cloud agents use it\. Billed to Acme\. Kept encrypted on the Varic server\./)
  assert.deepEqual(ofKind(d.tree, 'HolderBadge').map(b => [b.props.who, b.props.workspace]), [['team', 'Acme']])
  const srv = card('endpoint', [holder('team', target({ endpoint: { server: 'https://llm.acme.com' } })), holder('mine', target())], ['server'])
  const form = ofKind(dialog(click(srv, all(lines(srv.tree)[0], 'Button', /^Change$/)[0])).tree, 'ConnectForm')[0]
  assert.equal(form.props.initialUrl, 'https://llm.acme.com')
})

test('the picker groups My model per server: the team’s rows say the team’s, mine say Just me', async () => {
  const { loadTs } = await import('../test-support/ts_bundle.mjs')
  const K = await loadTs('../src/utils/keyLookup.ts')
  const { ModelPicker } = await load(`${SRC}components/ModelPicker/index.tsx`, { '../../providers/registry': R, '../../utils/keyLookup': K })
  const row = (id, source) => ({ id: `endpoint/${id}`, name: id, provider: 'endpoint', runtime: 'endpoint', capabilities: [], ...(source ? { source } : {}) })
  const providerSources = K.sourceLabels(K.withTeamServer({}, true), 'Acme', true, { held: ['endpoint'] })
  const h = mount(ModelPicker, { models: [row('team-m', 'team'), row('mine-m')], value: { model: '' }, onChange() {},
    connectedProviders: ['endpoint'], providerSources })
  const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model/.test(n.props['aria-label'] ?? ''))
  trigger.props.onClick?.()
  const tree = h.flush()
  const heads = all(tree, 'Text', /^My model · /).map(text)
  assert.deepEqual(heads, ['My model · Just me', 'My model · Acme team (through Varic)'])
})

test('a team change names the workspace its card drew, and none before a read', async () => {
  const sent = []
  globalThis.varic = {
    cloudRead: async () => ({ signedIn: true, data: { keys: [] }, workspace: { id: 9, name: 'Acme' } }),
    cloudProjectWrite: async change => { sent.push(change); return { ok: true, ...(change.provider === 'google' ? { harness_set: 'Gemini X' } : {}) } },
  }
  const told = []
  const { teamService } = await load(`${SRC}services/teamService.ts`, { '../utils/harnessNote': { harnessSetNote: n => { if (n) told.push(n) } } })
  await assert.rejects(teamService.saveKey(null, 'openai', 'sk-1'), /not been read yet/)
  assert.equal((await teamService.keys()).workspace, 9, 'a read says whose rows they are')
  await teamService.saveKey(9, 'openai', 'sk-1')
  await teamService.saveKey(4, 'openai', 'sk-2')
  assert.deepEqual(sent.map(c => c.workspace_id), [9, 4], 'each write names its own card’s workspace, not the last read’s')
  await teamService.saveKey(9, 'google', 'g-1')
  assert.deepEqual(told, ['Gemini X'], 'the team’s first connect says which harness it chose')
  delete globalThis.varic
})

test('a failed read marks the team rows drawn as last seen at once, never live and never blank', async () => {
  const answers = [{ data: { workspace: 'Acme', can_edit: true, keys: [{ provider: 'openai' }] }, error: '', at: '' }]
  const { useTeamTarget } = await load(`${SRC}components/ConnectProvider/teamTarget.ts`, {
    '../../services/teamService': { teamService: { keys: async () => answers.at(-1), server: async () => ({ data: null, error: answers.at(-1).error, at: '' }) } },
    '../../services/endpointService': { statusOf: s => s },
    '../../providers/registry': R,
    '../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
  })
  const Probe = ({ id }) => ({ type: 'probe', props: { t: useTeamTarget(id) } })
  const on = {}
  globalThis.addEventListener = (kind, fn) => { on[kind] = fn }
  globalThis.removeEventListener = () => {}
  const net = mount(Probe, { id: 78 })
  await net.settle()
  on.offline()
  const gone = net.flush().props.t
  assert.equal(gone.offline, 'You’re offline.', 'the network gone: last seen at once, no read to wait for')
  assert.ok(Date.parse(gone.at) > 0)
  delete globalThis.addEventListener
  delete globalThis.removeEventListener
  const h = mount(Probe, { id: 77 })
  await h.settle()
  assert.equal(h.tree.props.t.offline, '')
  answers.push({ data: null, error: 'Your Varic server could not be reached.', at: '' })
  await h.tree.props.t.reload()
  await h.settle()
  const t = h.tree.props.t
  assert.equal(t.held('openai').key, true, 'the rows drawn stay')
  assert.equal(t.offline, 'Your Varic server could not be reached.')
  assert.ok(Date.parse(t.at) > 0, 'marked from when they were read')
})

test('the wizard never replaces the workspace’s server in silence', async () => {
  const { replaced } = await load(`${SRC}pages/ProjectsPage/ProjectModal/replacedServer.ts`, {})
  assert.equal(replaced({ connected: true, host: 'http://gpu-01:8000' }, 'http://box:9000/v1'), 'http://gpu-01:8000')
  assert.equal(replaced({ connected: true, host: 'http://localhost:8000' }, 'http://127.0.0.1:8000/v1/'), '', 'the same server is no replacement')
  assert.equal(replaced({ connected: true, host: 'https://llm.acme.com' }, 'https://llm.acme.com/api/v1'), '', 'a path the stored host never had is no replacement')
  assert.equal(replaced({ connected: false, host: '' }, 'http://box:9000'), '')
  const { AiScopeField } = await load(`${SRC}pages/ProjectsPage/ProjectModal/AiScopeField.tsx`, {})
  const field = mount(AiScopeField, { value: 'workspace', onChange() {}, isCloudFlow: false, workspaceName: 'Acme', disabled: false, replaces: 'http://gpu-01:8000' }).tree
  assert.match(text(field), /This replaces the server the workspace uses now, http:\/\/gpu-01:8000\. Choose “This project only” to keep it\./)
  const project = mount(AiScopeField, { value: 'project', onChange() {}, isCloudFlow: false, workspaceName: 'Acme', disabled: false, replaces: 'http://gpu-01:8000' }).tree
  assert.doesNotMatch(text(project), /replaces/)
})

test('a model both servers list is a row under each, with that server’s own status; the passing one is picked', async () => {
  const { loadTs } = await import('../test-support/ts_bundle.mjs')
  const K = await loadTs('../src/utils/keyLookup.ts')
  const { ModelPicker } = await load(`${SRC}components/ModelPicker/index.tsx`, { '../../providers/registry': R, '../../utils/keyLookup': K })
  const row = (source, untested) => ({ id: 'endpoint/shared', name: 'shared', provider: 'endpoint', runtime: 'endpoint',
    capabilities: untested ? ['untested'] : [], ...(source ? { source } : {}) })
  const providerSources = K.sourceLabels(K.withTeamServer({}, true), 'Acme', true, { held: ['endpoint'] })
  const picked = []
  const h = mount(ModelPicker, { models: [row('', true), row('team', false)], value: { model: 'endpoint/shared' },
    onChange: v => picked.push(v), connectedProviders: ['endpoint'], providerSources })
  const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model/.test(n.props['aria-label'] ?? ''))
  trigger.props.onClick?.()
  // A gateway is one row of its own, under the models.
  const rows = ofKind(h.flush(), 'ModelRow').filter(r => !r.props.id.includes('-row-g:'))
  assert.equal(rows.length, 2, 'one row per server')
  assert.deepEqual(rows.map(r => [!!r.props.disabled, !!r.props.selected]), [[true, false], [false, true]],
    'mine untested and not pickable; the team’s passed, and it is the one the value runs on')
})

test('the create wizard shows the workspace’s server (the team’s) as connected, from the workspace', async () => {
  const { useDraftTarget } = await load(`${SRC}pages/ProjectsPage/ProjectModal/draft.tsx`, { '../../../providers/registry': R, '../../../components/ConnectProvider/target': { NOTHING: NONE } })
  const Probe = p => ({ type: 'probe', props: { t: useDraftTarget(p) } })
  const base = { isCloudFlow: true, conn: { rows: [] }, claude: { held: [], own: {}, lanes: {} }, myModel: { payload: null }, disabled: false }
  const team = mount(Probe, { ...base, workspaceServer: 'https://llm.acme.com' }).tree.props.t.held('endpoint')
  assert.deepEqual([team.server, team.inherited], ['llm.acme.com', true], 'the workspace’s, shown, never this line’s to remove')
  const none = mount(Probe, { ...base, workspaceServer: '' }).tree.props.t.held('endpoint')
  assert.equal(none.server, '')
  const own = mount(Probe, { ...base, workspaceServer: 'https://llm.acme.com', myModel: { payload: { base_url: 'http://box:8000/v1' } } }).tree.props.t.held('endpoint')
  assert.deepEqual([own.server, !!own.inherited], ['box:8000', false], 'its own server, when one is connected here')
})

test('one holder badge everywhere: the team’s and mine never look alike', async () => {
  const { HolderBadge } = await load(`${SRC}components/ConnectProvider/HolderBadge.tsx`, {})
  const team = mount(HolderBadge, { who: 'team', workspace: 'Acme' }).tree
  const mine = mount(HolderBadge, { who: 'mine', workspace: 'Acme' }).tree
  assert.equal(text(team), 'Everyone in Acme')
  assert.equal(text(mine), 'Only me · this computer')
  assert.notEqual(team.props.tone, mine.props.tone)
  assert.equal(kind(team), 'Badge', 'built on the design system’s Badge')
})

test('My model in the dialog: the badge in the title, the form flush, Test and Connect in the footer', async () => {
  const h = card('endpoint', [holder('team', target()), holder('mine', target())], ['server'])
  for (const who of ['mine', 'team']) {
    const d = dialog(click(h, all(lines(h.tree)[who === 'team' ? 0 : 1], 'Button', /^Connect$/)[0]))
    const tree = d.flush()
    assert.deepEqual(ofKind(tree, 'HolderBadge').map(b => b.props.who), [who], 'whose, as the badge beside the title')
    assert.doesNotMatch(text(tree), /Only you, on this computer/)
    assert.ok('actions' in ofKind(tree, 'ConnectForm')[0].props, 'the form puts its actions in the dialog footer')
    all(d.tree, 'Button', /^Cancel$/)[0].props.onClick()
    h.flush()
  }
  const { ConnectForm } = await load(`${SRC}components/ConnectProvider/server/ConnectForm.tsx`, {
    'react-dom': { createPortal: (node, at) => ({ type: 'portal', props: { at, children: node } }) },
    '../../../services/endpointService': { endpointService: { checksCatalog: () => new Promise(() => {}) } },
  })
  const slot = { id: 'footer' }
  const form = mount(ConnectForm, { scope: { workspaceId: 4 }, urlPlaceholder: 'https://x', keyNote: 'on this computer', onConnected() {}, actions: slot }).tree
  assert.equal(form.props.p, 0, 'flush with the dialog body')
  const portal = [...walk(form)].find(n => n.type === 'portal')
  assert.equal(portal.props.at, slot)
  assert.deepEqual(all(portal, 'Button').map(b => [text(b), !!b.props.disabled]), [['Test server', true], ['Connect', true]],
    'nothing to test yet: both plainly off; no Cancel of its own')
  assert.equal(all(form, 'Button').filter(b => !portal || ![...walk(portal)].includes(b)).length, 0, 'no primary in the body')
  assert.match(text(form), /The key is stored on this computer and sent only to this server\./)
})

test('holder lines: one row each, one height, a hairline between; one button style per act; "Not set up" never "—"', async () => {
  const mine = target({ endpoint: { server: 'http://gpu-01:8000' } }, { serverStatus: { connected: true, host: 'http://gpu-01:8000', models: ['q'], checks: {} } })
  const h = card('endpoint', [holder('team', target()), holder('mine', mine)], ['server'])
  const [team, me] = lines(h.tree)
  for (const r of [team, me]) assert.equal(r.props.h, '44px', 'the same row height')
  assert.deepEqual([team.props.borderTopWidth, me.props.borderTopWidth], [0, '1px'], 'a hairline between the two')
  const style = b => [text(b), b.props.variant, b.props.size, b.props.h, b.props.color ?? '']
  assert.deepEqual(all(team, 'Button').map(style), [['Connect', 'outline', 'sm', '28px', '']])
  assert.deepEqual(all(me, 'Button').map(style), [['Change', 'ghost', 'sm', '28px', ''], ['Disconnect', 'ghost', 'sm', '28px', 'danger.solid']])
  const empty = mount(HeldLine, { def: def('endpoint'), holder: holder('team', target()), held: NONE, inUse: false }).tree
  assert.equal(text(empty), 'Not set up')
  const { HolderBadge } = await load(`${SRC}components/ConnectProvider/HolderBadge.tsx`, {})
  const long = mount(HolderBadge, { who: 'team', workspace: 'aip-owner’s workspace with a very long name' }).tree
  assert.equal(long.props.title, 'Everyone in aip-owner’s workspace with a very long name', 'the whole name on hover')
  assert.deepEqual(long.props.maxW, { base: '45%', md: '240px' }, 'never wider than its slot')
  assert.ok(all(long, 'Text').some(t => t.props.truncate), 'cut with an ellipsis')
})

test('every provider shows its own brand mark, one size, labelled, readable in dark mode; My model the server glyph', async () => {
  const { ProviderMark } = await load(`${SRC}providers/marks.tsx`, { './registry': R })
  for (const p of R.PROVIDERS) {
    const m = mount(ProviderMark, { id: p.id }).tree
    if (p.id === 'anthropic') {
      assert.deepEqual([kind(m), m.props.tone, m.props.size, m.props.label], ['VendorMark', 'brand', 20, 'Claude logo'])
      continue
    }
    assert.equal(m.props.role, 'img', p.id)
    assert.equal(m.props['aria-label'], `${p.label} logo`)
    if (p.id === 'endpoint') { assert.equal(kind(m.props.children), 'Server'); continue }
    const svg = m.props.children
    assert.deepEqual([svg.props.width, svg.props.height], [20, 20], `${p.id}: the same size as every other`)
    assert.ok(m.props.color.base && m.props.color._dark, `${p.id}: its colour, with a dark-mode twin`)
  }
  assert.equal(mount(ProviderMark, { id: 'openai' }).tree.props.color._dark, '#ECECE7', 'the ink mark turns light in dark mode')
  assert.equal(mount(ProviderMark, { id: 'openai', muted: true }).tree.props.color, 'fg.default', 'a refused key stays ink')
  // The card and the connect dialog draw the same mark.
  const h = card('google', [holder('team', target()), holder('mine', target())], ['api_key'])
  assert.deepEqual(ofKind(h.tree, 'MarkTile').map(t => [t.props.id, t.props.muted]), [['google', false]])
  const d = dialog(click(h, all(lines(h.tree)[1], 'Button', /^Add$/)[0]))
  assert.deepEqual(ofKind(d.tree, 'MarkTile').map(t => t.props.id), ['google'])
})

test('the workspace harness picker lists the workspace’s My model and counts it as connected', async () => {
  const asked = []
  const { default: HarnessSection } = await load(`${SRC}pages/DevToolsPage/Harness/HarnessSection.tsx`, {
    '../../../services': { devtoolsService: { listHarnesses: (...a) => { asked.push(['list', ...a]); return new Promise(() => {}) } } },
    '../../../components/ConnectProvider/held': { heldProviders: (...a) => { asked.push(['held', ...a]); return Promise.resolve(['endpoint']) }, teamServerHeld: async () => false },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({}) },
    '../../../providers/registry': R,
  })
  const h = mount(HarnessSection, { projectId: null, workspaceId: 4, savedHarnessId: null, onAssigned() {} })
  await h.settle()
  assert.deepEqual(asked, [['list', null, 4], ['held', null, 4]], 'the list and the held providers are THIS workspace’s, My model included')
})

test('Settings › Harness on this computer: the team’s line and mine, In use on the one that runs', async () => {
  const calls = []
  let state = { mine: null, team: { id: 'claude', name: 'Claude Code', runnable: true }, in_use: 'team' }
  const service = { devtoolsService: {
    getMyHarness: async ws => { calls.push(['get', ws]); return state },
    setMyHarness: async (ws, id) => { calls.push(['set', ws, id]); return state },
    clearMyHarness: async ws => { calls.push(['clear', ws]); state = { ...state, mine: null, in_use: 'team' }; return state },
  } }
  const { HarnessHolders } = await load(`${SRC}pages/DevToolsPage/WorkspaceSettings/HarnessHolders.tsx`, { '../../../services': service, '../../../services/teamService': { teamService: {} } })
  const h = mount(HarnessHolders, { workspaceId: 4, workspace: 'Acme' })
  await h.settle()
  let [team, me] = lines(h.tree)
  assert.deepEqual([ofKind(team, 'HolderBadge')[0].props.who, ofKind(me, 'HolderBadge')[0].props.who], ['team', 'mine'])
  assert.deepEqual([ofKind(team, 'Value')[0].props.inUse, ofKind(me, 'Value')[0].props.held], [true, null], 'none of mine: the team’s runs')
  assert.deepEqual([buttons(team), buttons(me)], [['Change', 'Remove'], ['Choose']], 'set: Change and Remove; not set: Choose')
  // Choose: the one harness picker, scoped to this workspace, saving MINE.
  all(me, 'Button', /^Choose$/)[0].props.onClick()
  const picker = [...walk(h.flush())].find(n => n.props.assign)
  assert.deepEqual([picker.props.projectId, picker.props.workspaceId], [null, 4])
  await picker.props.assign('zz-mine')
  assert.deepEqual(calls.at(-1), ['set', 4, 'zz-mine'])
  // Mine set and runnable: in use; Remove asks first and falls back to the team.
  state = { mine: { id: 'zz-mine', name: 'Mine', runnable: true }, team: state.team, in_use: 'mine' }
  picker.props.onAssigned('zz-mine', 'Mine')
  await h.settle();
  [team, me] = lines(h.tree)
  assert.deepEqual([ofKind(team, 'Value')[0].props.inUse, ofKind(me, 'Value')[0].props.inUse], [false, true])
  assert.deepEqual(buttons(me), ['Change', 'Remove'])
  all(me, 'Button', /^Remove$/)[0].props.onClick()
  const ask = ofKind(h.flush(), 'ConfirmDialog')[0]
  assert.deepEqual([ask.props.title, ask.props.consequence], ['Remove your harness on this computer?', 'Runs here will use the team’s default instead.'])
  ask.props.onConfirm()
  await h.settle()
  assert.deepEqual(calls.at(-1), ['clear', 4])
  assert.equal(ofKind(lines(h.tree)[0], 'Value')[0].props.inUse, true)
})

test('the harness picker counts what the team holds and my servers, scoped to the workspace', async () => {
  const asked = []
  const { default: HarnessSection } = await load(`${SRC}pages/DevToolsPage/Harness/HarnessSection.tsx`, {
    '../../../services': { devtoolsService: { listHarnesses: async (...a) => { asked.push(a); return { harnesses: [], models: [], key_sources: { openai: 'team' } } } } },
    '../../../components/ConnectProvider/held': { heldProviders: async () => ['endpoint'], teamServerHeld: async () => true },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({}) },
    '../../../providers/registry': R,
    '../../../utils/keyLookup': await (await import('../test-support/ts_bundle.mjs')).loadTs('../src/utils/keyLookup.ts'),
  })
  const h = mount(HarnessSection, { projectId: null, workspaceId: 4, savedHarnessId: null, onAssigned() {} })
  await h.settle()
  assert.deepEqual(asked[0], [null, 4])
  const lib = [...walk(h.tree)].find(n => n.props && 'connectedProviders' in n.props)
  assert.deepEqual([...(lib?.props.connectedProviders ?? [])].sort(), ['endpoint', 'openai'], 'mine, the team’s key and the team’s server')
})

test('the model picker never moves on hover: fixed list column, fixed popover, the detail wraps inside', async () => {
  const { ModelPicker } = await load(`${SRC}components/ModelPicker/index.tsx`, { '../../providers/registry': R })
  const long = { id: 'endpoint/a-very-long-model-name-that-would-push-the-columns-around-2026', name: 'a-very-long-model-name-that-would-push-the-columns-around-2026', provider: 'endpoint', runtime: 'endpoint', capabilities: [] }
  const h = mount(ModelPicker, { models: [long, { ...long, id: 'endpoint/b', name: 'b' }], value: { model: 'endpoint/b' }, onChange() {}, connectedProviders: ['endpoint'] })
  const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model/.test(n.props['aria-label'] ?? ''))
  trigger.props.onClick?.()
  const tree = h.flush()
  const pop = ofKind(tree, 'PopoverContent')[0]
  assert.deepEqual([pop.props.w, pop.props.h], ['560px', '400px'], 'the popover keeps one size')
  const list = [...walk(tree)].find(n => n.props.flex === '0 0 260px')
  assert.ok(list && list.props.w === '260px', 'the list column is a fixed width')
  const detail = [...walk(tree)].find(n => n.props.flex === '1 1 0')
  assert.deepEqual([detail.props.minW, detail.props.overflowWrap, detail.props.overflowY], ['0', 'anywhere', 'auto'], 'the detail wraps and scrolls inside')
  assert.ok(all(tree, 'Text').some(t => t.props.truncate && t.props.title === long.name), 'a long name is cut, the whole on hover')
})

test('a new workspace chat opens on this computer’s harness model as its own pick; no default row', async () => {
  const { loadTs } = await import('../test-support/ts_bundle.mjs')
  const { useChatModels } = await load(`${SRC}pages/DevToolsPage/ChatTab/modelState.ts`, {
    '../../../services': { devtoolsService: { thisComputer: () => new Promise(() => {}),
      listHarnesses: async () => ({ models: [], key_sources: {}, chat_runtimes: undefined, team_workspace: null }) } },
    '../../../components/ConnectProvider/held': { heldProviders: () => new Promise(() => {}), teamServerHeld: async () => false },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({}) },
    '../../../components/ModelPicker': await loadTs('../src/components/ModelPicker/catalog.ts'),
    '../../../utils/keyLookup': await loadTs('../src/utils/keyLookup.ts'),
    '../../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
  })
  const row = { id: 'endpoint/q', name: 'q', provider: 'endpoint', runtime: 'endpoint', capabilities: [] }
  const picks = []
  const Probe = p => { useChatModels(p); return null }
  const run = async p => { const h = mount(Probe, p); await h.settle() }
  const args = { workspaceId: 4, setCatalog() {}, setChatDefaultModel() {}, setConnectedProviders() {}, setSelectedModel: m => picks.push(m),
    catalog: [row], connectedProviders: ['endpoint'], chatDefaultModel: 'endpoint/q' }
  await run({ ...args, projectId: null, selectedModel: '' })
  assert.deepEqual(picks, ['endpoint/q'], 'opened on the harness model, as a pick')
  picks.length = 0
  await run({ ...args, projectId: null, selectedModel: 'endpoint/q' })
  assert.deepEqual(picks, [], 'a chat with its own pick keeps it')
  await run({ ...args, projectId: 3, selectedModel: '' })
  assert.deepEqual(picks, [], 'a project chat keeps its "Project default"')
  const keyed = { id: 'gpt-x', name: 'GPT X', provider: 'openai', runtime: 'codex', capabilities: [] }
  await run({ ...args, projectId: null, selectedModel: '', catalog: [keyed], chatDefaultModel: 'gpt-x', connectedProviders: [] })
  assert.deepEqual(picks, [], 'nothing that can run: no pick, the picker asks to connect')
})

test('the harness editor keeps every model picker inside the card, Cancel secondary, no developer copy', async () => {
  const { EditorView } = await load(`${SRC}pages/DevToolsPage/Harness/HarnessEditor.tsx`, { '../../../components/ModelPicker': { ModelPicker: function ModelPicker() { return null }, defaultEffort: () => '' }, '../../../providers/registry': R, ...SHORT })
  const draft = { id: 1, name: 'Mine', description: '', readOnly: false, worker_model: 'endpoint/q', review_model: 'endpoint/q',
    worker_effort: '', review_effort: '', premap_enabled: true, arch_review_enabled: true, agent_models: {} }
  const tree = mount(EditorView, { draft, models: [], busy: false, error: null, onChange() {}, onDuplicate() {}, onSave() {}, onCancel() {} }).tree
  const slots = ofKind(tree, 'SlotRow')
  assert.equal(slots.length, 6, 'codezilla, the review head and each agent')
  const rows = slots.map(el => mount(el.type, el.props).tree)
  for (const g of rows) {
    assert.deepEqual(g.props.templateColumns, { base: '16px 22px minmax(0, 1fr)', md: '16px 22px minmax(0, 1fr) 280px' })
    const [, , info, picker] = g.props.children
    assert.equal(info.props.minW, '0')
    assert.deepEqual([picker.props.gridColumn, picker.props.minW], [{ base: '3', md: '4' }, '0'], 'a fixed column, under the name when narrow')
  }
  assert.equal(all(tree, 'Button', /^Cancel$/)[0].props.variant, 'outline')
  assert.doesNotMatch(text(tree), /backend|without a UI change/)
})

test('the team’s harness is chosen in the page: built-ins judged on what the team holds, saved on the drawn workspace', async () => {
  const calls = []
  let state = { mine: null, team: null, in_use: null }
  let teamKeys = [{ provider: 'openai' }, { provider: 'subscription' }]
  const service = { devtoolsService: { getMyHarness: async () => state } }
  const teamService = {
    keys: async () => ({ data: { keys: teamKeys }, error: '', at: '', workspace: 77 }),
    server: async () => ({ data: { connected: true }, error: '', at: '', workspace: 77 }),
    saveHarness: async (ws, id) => { calls.push(['save', ws, id]); state = { ...state, team: { id, name: 'Codex', runnable: true }, in_use: 'team' }; return {} },
    clearHarness: async ws => { calls.push(['clear', ws]); state = { ...state, team: null, in_use: null } },
  }
  const { HarnessHolders } = await load(`${SRC}pages/DevToolsPage/WorkspaceSettings/HarnessHolders.tsx`,
    { '../../../services': service, '../../../services/teamService': { teamService } })
  const sent = []
  const h = mount(HarnessHolders, { workspaceId: 4, workspace: 'Acme', onConnectTeam: () => sent.push('providers') })
  await h.settle()
  let [team] = lines(h.tree)
  assert.deepEqual(buttons(team), ['Choose'], 'not set up: Choose')
  assert.equal(all(team, 'Button', /^Choose$/)[0].props.variant, 'outline')
  all(team, 'Button', /^Choose$/)[0].props.onClick()
  await h.settle()
  const picker = [...walk(h.tree)].find(n => n.props.team)
  assert.deepEqual(picker.props.team.providers.sort(), ['endpoint', 'openai'], 'the team’s keys and server, never a sign-in')
  await picker.props.assign('codex')
  assert.deepEqual(calls.at(-1), ['save', 77, 'codex'], 'saved on the hosted workspace the team was read for')
  picker.props.onAssigned('codex', 'Codex')
  await h.settle();
  [team] = lines(h.tree)
  assert.deepEqual(buttons(team), ['Change', 'Remove'])
  all(team, 'Button', /^Remove$/)[0].props.onClick()
  await h.settle()
  const ask = ofKind(h.tree, 'ConfirmDialog')[0]
  assert.equal(ask.props.title, 'Remove the team’s harness?')
  ask.props.onConfirm()
  await h.settle()
  assert.deepEqual(calls.at(-1), ['clear', 77])
  assert.deepEqual(buttons(lines(h.tree)[0]), ['Choose'])
  // The team holds nothing: the picker says so and goes to connect one for everyone.
  teamKeys = []
  teamService.server = async () => ({ data: { connected: false }, error: '', at: '', workspace: 77 })
  all(lines(h.tree)[0], 'Button', /^Choose$/)[0].props.onClick()
  await h.settle()
  const empty = [...walk(h.tree)].find(n => n.props.team)
  assert.deepEqual(empty.props.team.providers, [])
  empty.props.onOpenProviders()
  assert.deepEqual(sent, ['providers'])
})

test('with nothing the team holds, the team’s harness picker says so plainly, never an empty list', async () => {
  const { default: HarnessSection } = await load(`${SRC}pages/DevToolsPage/Harness/HarnessSection.tsx`, {
    '../../../services': { devtoolsService: { listHarnesses: async () => ({ harnesses: [], models: [] }) } },
    '../../../components/ConnectProvider/held': { heldProviders: async () => [], teamServerHeld: async () => false },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({}) },
    '../../../providers/registry': R,
  })
  let went = 0
  const h = mount(HarnessSection, { projectId: null, workspaceId: 4, savedHarnessId: null, onAssigned() {},
    team: { providers: [], workspace: 'Acme' }, onOpenProviders: () => { went += 1 } })
  await h.settle()
  assert.match(text(h.tree), /Your team has no AI provider yet\. Connect one for everyone first\./)
  all(h.tree, 'Button', /for everyone/)[0].props.onClick()
  assert.equal(went, 1)
})

test('a person’s library never shows a team word; the team’s shows no "Yours"', async () => {
  const { LibraryView } = await load(`${SRC}pages/DevToolsPage/Harness/HarnessLibrary.tsx`, { '../../../providers/registry': R, ...SHORT })
  const hs = [{ id: 'claude', name: 'Claude Code', is_builtin: true, description: '', worker_model: '', review_model: '', agent_models: {} },
    { id: 'zz', name: 'Ours', is_builtin: false, team: true, description: '', worker_model: '', review_model: '', agent_models: {} }]
  const props = { where: 'Acme', harnesses: hs, models: [], assignedId: null, pendingId: null, busy: false, saving: false, justSaved: false,
    error: null, onPick() {}, onSave() {}, onNew() {}, onOpen() {}, onDuplicate() {}, onDelete() {} }
  const team = mount(LibraryView, { ...props, team: true }).tree
  assert.doesNotMatch(text(team), /Yours/)
  assert.match(text(team), /Claude Code[^]*Your team’s[^]*Ours/)
  assert.doesNotMatch(text(mount(LibraryView, props).tree), /Your team’s/)
})

test('the connect dialog is the same cards, scoped to the caller, with one Done; Done after a change reads again', async () => {
  const proj = target({}, { scope: { projectId: 3 }, reload: async () => [] })
  const { useConnectProvider } = await load(`${SRC}components/ConnectProvider/index.tsx`, {
    '../../providers/registry': R, './target': { useSavedTarget: () => proj },
  })
  let changed = 0
  const h = mount(p => useConnectProvider(p), { projectId: 3, workspaceId: 4, onChanged: () => { changed += 1 } })
  const asked = h.tree.connect('openai')
  const tree = h.flush()
  const cards = ofKind(tree.dialog, 'ConnectCards')[0]
  assert.deepEqual([cards.props.scope, cards.props.only], [{ projectId: 3 }, ['openai']])
  assert.deepEqual(all(tree.dialog, 'Button').map(text), ['Done'], 'one way out')
  cards.props.onChange('openai')
  await h.settle()
  all(h.tree.dialog, 'Button', /^Done$/)[0].props.onClick()
  assert.equal(await asked, false, 'not this project’s yet: the picker does not reopen on it')
  assert.equal(changed, 1, 'the caller reads again')

  // A project's cards: its own line first, then the workspace's, under what it falls back to.
  const { ConnectCards } = await load(`${SRC}components/ConnectProvider/ConnectCards.tsx`, {
    './holders': { ...(await load(`${SRC}components/ConnectProvider/holders.ts`)),
      useWorkspaceHolders: () => ({ holders: [holder('team', target()), holder('mine', target())], ws: 'Acme' }) },
    '../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 4, name: 'Acme' }) },
    '../../hooks/useTeamRows': { hostWhere: () => 'app' },
    '../../utils/runnerStatus': { isAppBackendHost: () => true },
  })
  const p = mount(ConnectCards, { scope: { projectId: 3 }, target: proj, onChange() {} }).tree
  assert.deepEqual(ofKind(p, 'ProviderList')[0].props.holders.list.map(x => x.who), ['project', 'team', 'mine'])
  assert.equal(ofKind(p, 'WorkspaceFallback').length, 1)
  const w = mount(ConnectCards, { scope: { workspaceId: 4 }, target: null, onChange() {} }).tree
  assert.deepEqual(ofKind(w, 'ProviderList')[0].props.holders.list.map(x => x.who), ['team', 'mine'])
  assert.equal(ofKind(w, 'WorkspaceFallback').length, 0)
})

test('the create wizard connects through the same dialog: a key is held on its lane, a sign-in marked connected', async () => {
  const rows = { conn: [], api_key: [], subscription: [] }
  const lane = k => ({ setRows: f => { rows[k] = f(rows[k]) }, rows: rows[k], remove() {} })
  const { useDraftTarget } = await load(`${SRC}pages/ProjectsPage/ProjectModal/draft.tsx`, {
    './transport': { useConnTransport: () => ({ reject: () => null, start: async () => ({ ok: true }) }) },
    '../../../components/ProviderConnections': { credRejection: () => null, rowDelivers: () => false },
  })
  const t = mount(p => useDraftTarget(p), { isCloudFlow: false, conn: lane('conn'), disabled: false, myModel: { payload: null, reset() {} },
    claude: { held: [], own: {}, lanes: { api_key: lane('api_key'), subscription: lane('subscription') } } }).tree
  assert.deepEqual(await t.transport('api_key').save('openai', 'sk-1'), { ok: true })
  assert.deepEqual(rows.conn.map(r => [r.kind, r.status, r.token]), [['openai', 'token', 'sk-1']], 'held, not stored')
  await t.transport('subscription').start('anthropic')
  assert.deepEqual(rows.subscription.map(r => [r.kind, r.status]), [['anthropic', 'connected']])
})

test('the Local create wizard draws the team’s line beside its own, as Settings does: the team’s key is said once, on the team’s', async () => {
  const lane = { setRows() {}, rows: [], remove() {} }
  const { useDraftTarget } = await load(`${SRC}pages/ProjectsPage/ProjectModal/draft.tsx`, {
    './transport': { useConnTransport: () => ({}) },
    '../../../components/ProviderConnections': { credRejection: () => null, rowDelivers: () => false },
    '../../../components/ConnectProvider/target': { NOTHING: NONE },
  })
  const claude = { held: ['api_key'], heldProviders: ['openai', 'anthropic', 'openrouter'], teamProviders: ['anthropic', 'openrouter'],
    own: {}, lanes: { api_key: lane, subscription: lane } }
  const draft = teamShown => mount(p => useDraftTarget(p), { isCloudFlow: false, conn: lane, disabled: false, myModel: { payload: null, reset() {} }, claude, teamShown }).tree
  const beside = draft(true)
  assert.deepEqual(['openrouter', 'anthropic'].map(id => beside.held(id).key), [false, false], 'the team’s line says it')
  assert.deepEqual([beside.held('openai').key, beside.held('openai').inherited], [true, true], 'just me: still this line’s')
  // No team line to say it (the team’s rows not read yet): this line still says a key is there.
  assert.deepEqual(['openrouter', 'anthropic'].map(id => draft(false).held(id).inherited), [true, true])

  const { teamHolder, draftHolder } = await load(`${SRC}components/ConnectProvider/holders.ts`)
  const team = target({ openrouter: { key: true } }, { workspace: 'Acme', hosted: 9, offline: '', at: '', known: true })
  const h = card('openrouter', [teamHolder(team, 'Change the team’s keys in Settings › AI providers.'), draftHolder(beside, true, true)], ['api_key'])
  assert.deepEqual(lines(h.tree).map(r => ofKind(r, 'HolderBadge')[0].props.who), ['team', 'mine'])
  assert.deepEqual(lines(h.tree).map(r => ofKind(r, 'HeldLine')[0].props.held.key), [true, false])
  const acts = all(lines(h.tree)[0], 'Button')
  assert.deepEqual(acts.map(b => [text(b), !!b.props.disabled]), [['Replace', true], ['Remove', true]], 'changed in Settings, not from a create')
  assert.equal(teamHolder(team).locked, '')
})

test('the wizard’s "replaces the workspace’s server" warning agrees with the backend on every shared pair', async () => {
  const { readFileSync } = await import('node:fs')
  const pairs = JSON.parse(readFileSync(fileURLToPath(new URL('../../../services/backend/devtools/shared_rules/same_server.json', import.meta.url)), 'utf8')).pairs
  const { replaced } = await load(`${SRC}pages/ProjectsPage/ProjectModal/replacedServer.ts`)
  for (const [stored, typed, same] of pairs) {
    const host = stored.replace(/^(\w+:\/\/[^/]+).*$/, '$1')  // what a read publishes (`_host_of`)
    assert.equal(replaced({ connected: true, host }, typed) === '', same, `${stored} vs ${typed}`)
  }
})
