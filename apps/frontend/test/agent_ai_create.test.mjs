// Create via AI keeps its place: a trip to another tab or agent and a reload come back to the setup
// and what was typed, only an agent nobody worked on is taken back, Cancel asks before work goes,
// connecting never covers the app, a connect dialog closed with nothing new asks no model and keeps the questions, and an
// apply's webhook URL or failure goes with the next turn.
// Run: node --test apps/frontend/test/agent_ai_create.test.mjs
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
globalThis.window ??= globalThis
const store = new Map()
globalThis.sessionStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
const everyWindow = new Map()
globalThis.localStorage = { getItem: k => everyWindow.get(k) ?? null, setItem: (k, v) => everyWindow.set(k, v), removeItem: k => everyWindow.delete(k) }
const forget = () => { store.clear(); everyWindow.clear() }
beforeEach(forget)
const SETUP = 'varic.agents.setup'
const agent = (id, more = {}) => ({ id, name: `A${id}`, instructions: '', proactive: '', project_id: null, workspace_id: 4, working: 0, last_turn: null, ...more })
const later = () => { let done, fail; const promise = new Promise((r, j) => { done = r; fail = j }); return { promise, done, fail } }

const KEY = id => `varic.agents.ai.${id}`
/** What a blank agent is made with, as the server returns it. */
const BLANK = { name: 'Untitled agent', instructions: '', model: '', provider: '', effort: '', tools: ['read', 'ls', 'find', 'grep'], repos: [],
  sources: { ids: null, change: [] }, network: true, sandbox: true, worktree: false, approvals: 'ask', rules: [], proactive: '', proactive_tz: '',
  project_id: null, workspace_id: 4, box_id: null, template: '', session: 0, working: 0, last_turn: null, updated_at: 'a' }
const made = (id, more = {}) => ({ id, ...BLANK, ...more })
const CHAT = [{ role: 'user', text: 'hi', shown: 'hi' }]
const FORM = { name: BLANK.name, instructions: '' }
/** Saved state as the setup of `row` leaves it. */
const leaves = (row, more = {}) => store.set(KEY(row.id), JSON.stringify({ asMade: row, form: { name: row.name, instructions: row.instructions }, messages: [], typing: '', ...more }))

/** The Agents tab on its own list reads, the workspace not known yet (as on every mount). `server`:
 *  the agents as the server holds them now; `url`: the address, which it rewrites. */
async function tab(t, { query = '', server = new Map(), triggers = [], wsp = {}, groups = {} } = {}) {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const lists = [], deleted = [], asked = []
  const workspace = { now: undefined, ...wsp }
  const url = { now: new URLSearchParams(query) }
  const { hostedAsk } = await load(fileURLToPath(new URL('../src/utils/teamRows.ts', import.meta.url)))
  const { default: Tab } = await load(`${DIR}index.tsx`, {
    'react-router-dom': { useSearchParams: () => [url.now, next => { url.now = next(url.now) }] },
    '../../../services/agentsLocalService': { agentsLocalService: {
      listAgents: () => { const l = later(); lists.push(l); return l.promise }, health: async () => ({}),
      getAgent: async id => { if (!server.has(id)) throw new Error('404'); return server.get(id) },
      createAgent: async input => { const row = made(50, { name: input.name }); server.set(50, row); return row },
      updateAgent: async (id, patch) => { server.set(id, { ...server.get(id), ...patch }); return server.get(id) },
      // As the server judges it: gone only as it was made, with nothing that starts it.
      deleteUntouched: async (id, asMade) => {
        asked.push(asMade)
        if (!server.has(id)) throw new Error('404')
        if (triggers.length || JSON.stringify(server.get(id)) !== JSON.stringify(asMade)) return false
        deleted.push(id); server.delete(id); return true
      },
      deleteAgent: async id => { deleted.push(id); server.delete(id); return [] } } },
    '../../../services/agentsTriggerService': { agentsTriggerService: { list: async () => triggers, fires: async () => [] } },
    '../../../utils/apiError': { extractError: (e, s) => s },
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => workspace.now },
    '../../../auth/useCloudAccount': { hasCloudAccount: () => false, useCloudAccount: () => null },
    '../../../hooks/useTeamRows': { hostWhere: () => 'app', useTeamRows: () => ({ rows: [] }) },
    '../../../utils/teamRows': { groupsFor: () => ({ mine: true, ...groups }), hostedAsk, MINE_PATH: {} },
  })
  const h = mount(Tab, { projectId: 0 })
  const one = name => all(h.tree, name)[0]
  return { h, lists, deleted, asked, server, url, one, known: () => { workspace.now = { id: 4, name: 'W' }; h.render() },
    switchTo: id => { workspace.now = { id, name: 'X' }; h.render() },
    /** Every list waited for, answered with what the server holds. */
    listed: async () => { lists.forEach(l => l.done([...server.values()])); await h.settle() },
    detail: () => one('AgentDetail')?.props, shows: name => all(h.tree, name).length > 0 }
}
/** A tab on agents 1 and 4 with the workspace known and listed. */
async function ready(t, opts = {}) {
  const at = await tab(t, { ...opts, server: new Map([[1, made(1, { name: 'One' })], [4, made(4, { name: 'Four' })], ...(opts.server ?? [])]) })
  at.known()
  await at.listed()
  return at
}
async function startBlank(at) {
  if (!at.shows('AgentList')) at.one('Home').props.onNew()
  else at.one('AgentList').props.onNew()
  await at.h.settle()
  const blank = at.one('TemplateGallery').props.onBlank()
  await at.h.settle()
  at.lists.at(-1).done([...at.server.values()])
  await blank
  await at.h.settle()
  leaves(at.detail().agent)  // the page's own first write, which needs it rendered
}

test('back from another tab: the first, superseded list never ends the setup', async t => {
  store.set(SETUP, '9')
  const { h, lists, deleted, known, shows } = await tab(t)
  known()
  lists[0].done([agent(9)])
  await h.settle()
  assert.equal(store.get(SETUP), '9')
  assert.equal(shows('Home'), false)
  lists[1].done([agent(9)])
  await h.settle()
  assert.equal(all(h.tree, 'AgentDetail')[0].props.agent.id, 9)
  assert.ok(all(h.tree, 'AgentDetail')[0].props.setup, 'still on its setup')
  assert.deepEqual([store.get(SETUP), deleted], ['9', []])
})

test('a list that failed says nothing about the setup', async t => {
  store.set(SETUP, '9')
  const { h, lists, known } = await tab(t)
  known()
  lists[0].fail(new Error('x')); lists[1].fail(new Error('down'))
  await h.settle()
  assert.equal(store.get(SETUP), '9')
})

test('a setup whose agent is gone ends on Home', async t => {
  store.set(SETUP, '9')
  const { h, lists, deleted, known, shows } = await tab(t)
  known()
  lists[0].done([]); lists[1].done([agent(1)])
  await h.settle()
  assert.deepEqual([store.has(SETUP), shows('Home'), deleted], [false, true, []])
})

test('an untouched setup agent is taken back when another agent, Home or New agent is opened', async t => {
  for (const go of [at => at.one('AgentList').props.onSelect(1), at => at.one('AgentList').props.onHome(), at => at.one('AgentList').props.onNew()]) {
    forget()
    const at = await ready(t)
    await startBlank(at)
    go(at)
    await at.h.settle()
    assert.deepEqual([at.deleted, store.has(KEY(50)), store.has(SETUP)], [[50], false, false])
    at.h.unmount(); t.mock.timers.reset()
  }
})

test('a setup agent anybody worked on stays when it is left, and opening it comes back to the setup', async t => {
  const row = made(9)
  const local = { 'a typed name': { form: { ...FORM, name: 'Mine' } }, 'typed instructions': { form: { ...FORM, instructions: 'Do it' } },
    'a chat': { messages: CHAT }, 'an unapplied draft': { messages: [...CHAT, { role: 'assistant', text: '', reply: { draft: { name: 'D' } } }] },
    'a message not sent': { typing: 'watch my' }, 'a setting still on its way': { changed: true }, 'no record of how it was made': { asMade: undefined } }
  const onServer = { name: 'N', instructions: 'I', tools: ['read'], model: 'm', provider: 'p', effort: 'high', approvals: 'auto', sources: { ids: [], change: [] },
    repos: ['o/r'], network: false, sandbox: false, worktree: true, rules: [{ pattern: 'x', action: 'ask' }], proactive: '0 * * * *', project_id: 7,
    last_turn: { id: 3 } }
  const cases = [...Object.entries(local).map(([said, saved]) => [said, saved, row, []]),
    ...Object.entries(onServer).map(([k, v]) => [`server ${k}`, {}, { ...row, [k]: v }, []]),
    ['a trigger', {}, row, [{ id: 1, agent_id: 9, config: {} }]], ['a route to it', {}, row, [{ id: 1, agent_id: 2, config: { routes: [{ agent_id: 9 }] } }]],
    ['a read that failed', {}, null, []]]
  for (const [said, saved, now, triggers] of cases) {
    forget(); store.set(SETUP, '9'); leaves(row, saved)
    const before = store.get(KEY(9))
    const at = await ready(t, { server: [[9, row]], triggers })
    assert.equal(at.detail().agent.id, 9, said)
    now ? at.server.set(9, now) : at.server.delete(9)
    at.one('AgentList').props.onSelect(1)
    await at.h.settle()
    assert.deepEqual([at.deleted, at.detail().agent.id, at.detail().setup, store.get(KEY(9))], [[], 1, undefined, before], said)
    const key = at.one('AgentDetail').key
    at.one('AgentList').props.onSelect(9)
    await at.h.settle()
    assert.ok(at.detail().setup, `${said}: back on its setup`)
    assert.notEqual(at.one('AgentDetail').key, key)
    at.h.unmount(); t.mock.timers.reset()
  }
})

test('the model Varic picked is how it was made, not work', async () => {
  const S = await load(`${DIR}AiCreate/saved.ts`)
  leaves(made(9))
  S.prefilled(9, { provider: 'p', model: 'm' })
  assert.deepEqual(S.readSaved(9).asMade, made(9, { provider: 'p', model: 'm' }))
  assert.deepEqual([S.hasWork(S.readSaved(9)), S.workedOn(9)], [false, false])
})

test('a chat the storage has no room for is still work, and is kept while the page is open', async t => {
  const S = await load(`${DIR}AiCreate/saved.ts`)
  leaves(made(9))
  const set = t.mock.method(sessionStorage, 'setItem', () => { throw new Error('QuotaExceededError') })
  S.writeSaved(9, { messages: CHAT })
  assert.ok(S.hasWork(S.readSaved(9)) && S.hasSaved(9))
  assert.equal(store.has(KEY(9)), false, 'no older copy that reads as untouched')
  set.mock.restore()
})

test('Cancel takes back an untouched agent at once, and asks before anything a person did goes', async t => {
  const at = await ready(t)
  await startBlank(at)
  at.detail().setup.onCancel()
  await at.h.settle()
  assert.deepEqual([at.deleted, at.one('DiscardDialog').props.agent, at.shows('TemplateGallery')], [[50], null, true])
  await startBlank(at)
  leaves(at.detail().agent, { form: { ...FORM, instructions: 'Do it' } })
  at.detail().setup.onCancel()
  await at.h.settle()
  assert.equal(at.deleted.length, 1, 'nothing went yet')
  assert.equal(at.one('DiscardDialog').props.agent.id, 50)
  at.one('DiscardDialog').props.onKeep()
  at.h.flush()
  assert.ok(at.detail().setup && store.has(KEY(50)), 'kept as it was')
  at.detail().setup.onCancel()
  await at.h.settle()
  at.one('DiscardDialog').props.onDiscard(at.detail().agent)
  await at.h.settle()
  assert.deepEqual([at.deleted, store.has(KEY(50)), at.shows('TemplateGallery')], [[50, 50], false, true])
})

test('an agent made from a template is never deleted: its Cancel asks only when typing or a chat would go', async t => {
  const row = made(9, { name: 'Notes', instructions: 'Write notes', template: 'notes' })
  store.set(SETUP, '9'); leaves(row)
  const at = await ready(t, { server: [[9, row]] })
  leaves(row, { form: { name: 'Notes', instructions: 'Write short notes' } })
  at.detail().setup.onCancel()
  await at.h.settle()
  assert.equal(at.one('DiscardDialog').props.agent.id, 9)
  at.one('DiscardDialog').props.onDiscard(row)
  await at.h.settle()
  assert.deepEqual([at.deleted, at.detail().agent.id, at.detail().setup, store.has(KEY(9))], [[], 9, undefined, false])
})

test('only a save or deleting the agent clears its setup, and its triggers’ pages are still the setup', async t => {
  const at = await ready(t)
  await startBlank(at)
  at.detail().onTrigger('new')
  await at.h.settle()
  assert.deepEqual([at.deleted, store.get(SETUP)], [[], '50'])
  at.one('TriggersView').props.onBack()
  await at.h.settle()
  await at.detail().setup.onSave({ name: 'Mine', instructions: 'Do it' }, false)
  await at.h.settle()
  assert.deepEqual([at.detail().setup, store.has(KEY(50)), at.deleted], [undefined, false, []])
})

test('New agent after a link to another: the address follows, and a reload is back on the setup', async t => {
  const at = await ready(t, { query: 'tab=agents&agent=4' })
  assert.equal(at.detail().agent.id, 4)
  await startBlank(at)
  assert.equal(at.url.now.toString(), 'tab=agents&agent=50')
  leaves(at.detail().agent, { form: { ...FORM, instructions: 'Do it' } })
  at.h.unmount(); t.mock.timers.reset()
  const again = await ready(t, { query: at.url.now.toString(), server: [[50, made(50)]] })
  assert.equal(again.detail().agent.id, 50)
  assert.ok(again.detail().setup)
  assert.deepEqual(again.deleted, [])
  again.one('AgentList').props.onHome()
  await again.h.settle()
  assert.equal(again.url.now.toString(), 'tab=agents', 'left: the address names it no more')
})

test('a link to another agent opens that one, and a setup with work waits for its own', async t => {
  for (const [work, want] of [[{ messages: CHAT }, []], [{}, [9]]]) {
    forget(); store.set(SETUP, '9'); leaves(made(9), work)
    const at = await ready(t, { query: 'tab=agents&agent=4', server: [[9, made(9)]] })
    await at.h.settle()
    assert.deepEqual([at.detail().agent.id, at.detail().setup, at.deleted, at.url.now.get('agent')], [4, undefined, want, '4'])
    at.h.unmount(); t.mock.timers.reset()
  }
})

test('work in another window, and a server that refuses or does not answer, keep the agent', async t => {
  for (const [said, spoil] of [['a chat in another window', () => everyWindow.set('varic.agents.work.50', '1')],
    ['a storage nobody can read', () => t.mock.method(localStorage, 'getItem', () => { throw new Error('SecurityError') })],
    ['a change the server has', at => at.server.set(50, { ...at.server.get(50), model: 'm' })], ['no answer', at => at.server.delete(50)]]) {
    forget()
    const at = await ready(t)
    await startBlank(at)
    spoil(at)
    at.one('AgentList').props.onSelect(1)
    await at.h.settle()
    assert.deepEqual([at.deleted, store.has(KEY(50))], [[], true], said)
    at.h.unmount(); t.mock.restoreAll(); t.mock.timers.reset()
  }
  forget()
  const S = await load(`${DIR}AiCreate/saved.ts`)
  leaves(made(9))
  S.writeSaved(9, { messages: CHAT })
  store.clear()
  assert.equal(S.workedOn(9), true, 'another window knows of the chat')
})

test('the app asking this open page for a new team agent shows the gallery, and the setup left waits in its own agent', async t => {
  const at = await ready(t, { query: 'tab=agents&new=team', groups: { mineLink: true } })
  await startBlank(at)
  leaves(at.detail().agent, { messages: CHAT })
  const before = store.get(KEY(50))
  at.url.now = new URLSearchParams('tab=agents&new=team&template=notes')
  at.h.render()
  await at.h.settle()
  assert.deepEqual([at.one('TemplateGallery')?.props.initial, at.shows('AgentDetail'), at.deleted, store.get(KEY(50))], ['notes', false, [], before])
  at.one('AgentList').props.onSelect(50)
  await at.h.settle()
  assert.deepEqual([at.detail().agent.id, !!at.detail().setup, at.url.now.get('agent')], [50, true, '50'])
})

test('a list slower than the poll is still shown; one older than what is shown is not', async t => {
  const at = await tab(t)
  at.known()
  t.mock.timers.tick(5000)
  t.mock.timers.tick(5000)
  const [, first, second, third] = at.lists
  first.done([agent(1)])
  await at.h.settle()
  assert.deepEqual(at.one('Home')?.props.agents.map(a => a.id), [1])
  third.done([agent(1), agent(2)])
  await at.h.settle()
  second.done([])
  await at.h.settle()
  assert.deepEqual(at.one('Home').props.agents.map(a => a.id), [1, 2])
})

test('leaving the page for another tab never rewrites the address it left for', async t => {
  const at = await ready(t)
  await startBlank(at)
  at.url.now = new URLSearchParams('tab=integrations')
  at.h.unmount()
  assert.equal(at.url.now.toString(), 'tab=integrations')
})

test('another workspace: the untouched setup agent of the last one is taken back', async t => {
  store.set(SETUP, '9'); leaves(made(9))
  const at = await ready(t, { server: [[9, made(9)], [2, made(2, { workspace_id: 5 })]] })
  at.switchTo(5)
  await at.listed()
  assert.deepEqual([at.deleted, store.has(SETUP)], [[9], false])
})

test('in the desktop app with a cloud account, every Connect shows this computer’s own, never the server’s page', async () => {
  const opened = []
  const before = globalThis.varic
  globalThis.varic = { cloudAccount: async () => ({}), openCloud: async p => { opened.push(p); return { ok: true } } }
  const slack = { shown: [{ kind: 'cloud', manage: false }, { kind: 'computer', manage: true }], status: null, other: null, setStatus() {}, load: async () => {} }
  const { ConnectDialog } = await load(`${DIR}ConnectDialog.tsx`, {
    '../../../components/SlackConnect/useSlack': { useSlackKinds: () => slack },
    '../../../auth/useCloudAccount': { hasCloudAccount: () => true } })
  let closed = 0
  const shown = place => mount(ConnectDialog, { place, here: true, onClose: () => { closed++ } }).tree
  for (const [section, tracker] of [['sources', undefined], ['sources', 'Jira'], [undefined, undefined], ['github', undefined]]) {
    const tree = shown({ title: 'Connect', section, tracker, projectId: null })
    assert.deepEqual([...walk(tree)].filter(n => 'initialSection' in n.props).map(n => n.props), [{ projectId: null, isLocal: true, initialSection: section, tracker, scopeName: 'this computer' }])
    assert.equal(all(tree, 'Button', /^Done$/).length, 1)
  }
  assert.equal(all(shown({ title: 'GitHub', projectId: null, mine: 4 }), 'MyGitHub')[0].props.workspaceId, 4)
  // Slack is one dialog, not a dialog over Integrations, and has no door to the server's page.
  const place = shown({ title: 'Connect Slack', projectId: null, slack: 'computer' })
  assert.equal(place.type.name, 'SlackPlace')
  const dialog = mount(place.type, place.props).tree
  assert.deepEqual([dialog.type.name, dialog.props.shown, dialog.props.start], ['SlackDialog', [{ kind: 'computer', manage: true }], 'computer'])
  dialog.props.onClose()
  assert.deepEqual([closed, opened], [1, []])
  globalThis.varic = before
})

const REPLY = { text: '', raw: 'r', questions: null, draft: null, needs: [{ kind: 'github', label: 'GitHub', why: '' }], connected: ['provider'], problems: [], model: 'm' }
const ASKED = [{ id: 'q1', text: 'Which?', multi: false, options: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }] }]
async function chat(reply, needs = async () => ({ needs: reply.needs, connected: reply.connected })) {
  const turns = []
  const { useAiCreate, NOTHING_NEW } = await load(`${DIR}AiCreate/useAiCreate.ts`, {
    '../../../../services/agentsDraftService': { agentsDraftService: { turn: async b => { turns.push(b); return reply }, needs } },
    '../../../../services/agentsLocalService': { agentsLocalService: { updateAgent: async () => { if (chat.fails) throw new Error(); return agent(9) } } },
    '../../../../services/agentsTriggerService': { agentsTriggerService: { create: async t => ({ id: 1, kind: t.kind, config: t.config, url: 'https://hook' }), remove: async () => {}, list: async () => [] } },
    '../../../../utils/apiError': { extractError: (e, s) => s },
  })
  const h = mount(useAiCreate, { agent: agent(9), triggers: [], kept: false, form: () => ({ name: 'N', instructions: '' }),
    onSaved() {}, onTriggersChanged() {}, onFill() {}, onFilled() {} })
  h.tree.send('hello')
  await h.settle()
  return { h, turns, NOTHING_NEW }
}

test('a message typed and not sent is kept with the setup, and goes once it is sent', async () => {
  const { useAiCreate } = await load(`${DIR}AiCreate/useAiCreate.ts`, {
    '../../../../services/agentsDraftService': { agentsDraftService: { turn: async () => REPLY } },
    '../../../../services/agentsLocalService': {}, '../../../../services/agentsTriggerService': {}, '../../../../utils/apiError': {} })
  const { Composer } = await load(`${DIR}AiCreate/Composer.tsx`, { '../agentModels': { useAgentModelPicker: () => ({ models: [] }) },
    '../../../../services': { devtoolsService: { listHarnesses: async () => ({}) } } })
  const open = () => mount(useAiCreate, { agent: agent(9), triggers: [], kept: true, form: () => FORM, onSaved() {}, onTriggersChanged() {}, onFill() {}, onFilled() {} })
  const box = chat => mount(Composer, { chat, agent: agent(9), placeholder: '', inputRef: {} }).tree
  const h = open()
  all(box(h.tree), 'Textarea')[0].props.onChange({ target: { value: 'watch my repo' } })
  h.flush(); h.unmount()
  const again = open()
  assert.equal(all(box(again.tree), 'Textarea')[0].props.value, 'watch my repo')
  all(box(again.tree), 'Button')[0].props.onClick()
  await again.settle()
  assert.equal(again.tree.typing, '')
  assert.equal(JSON.parse(store.get(KEY(9))).typing, '')
})

test('a connect dialog closed with nothing new asks no model and keeps the reply', async () => {
  const { h, turns, NOTHING_NEW } = await chat({ ...REPLY, questions: ASKED })
  await h.tree.recheck(); await h.settle()
  assert.equal(turns.length, 1)
  assert.equal(h.tree.checkNote, NOTHING_NEW)
  assert.deepEqual(h.tree.messages.at(-1).reply.questions, ASKED)
})

test('connected while questions wait: the need goes, the questions stay, no model is asked', async () => {
  const { h, turns } = await chat({ ...REPLY, questions: ASKED }, async () => ({ needs: [], connected: ['provider', 'github'] }))
  await h.tree.recheck(); await h.settle()
  assert.equal(turns.length, 1)
  assert.deepEqual([h.tree.messages.length, h.tree.messages[1].reply.needs, h.tree.messages[1].reply.questions], [2, [], ASKED])
})

test('connected with nothing waiting: the AI goes on with it', async () => {
  const { h, turns } = await chat(REPLY, async () => ({ needs: [], connected: ['provider', 'github'] }))
  await h.tree.recheck(); await h.settle()
  assert.equal(turns.length, 2)
  assert.equal(h.tree.messages[2].hidden, true)
})

test('an apply’s webhook URL and its failure belong to that draft until the next turn', async () => {
  const draft = { triggers: [{ kind: 'webhook', config: {} }] }
  const { h } = await chat({ ...REPLY, draft })
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual(h.tree.outcome, { index: 1, error: '', hooks: ['https://hook'] })
  h.tree.send('change it'); await h.settle()
  assert.equal(h.tree.outcome, null)
  chat.fails = true
  await h.tree.apply(3, false); await h.settle()
  assert.match(h.tree.outcome.error, /Couldn’t save the setup/)
  assert.equal(h.tree.outcome.index, 3)
  h.tree.send('again'); await h.settle()
  assert.equal(h.tree.outcome, null)
  chat.fails = false
})

test('a tracker need connects the tracker it names, for an agent in a workspace or in a project', async () => {
  const needs = await load(`${DIR}TemplateGallery/Needs.tsx`, {
    '../../../../components/ConnectProvider': { useConnectProvider: () => ({ connectAny: async () => true, dialog: null }) },
    '../../../../hooks/useActiveWorkspaceId': { useActiveWorkspaceId: () => 4 } })
  const { NeedsCard } = await load(`${DIR}AiCreate/NeedsCard.tsx`, { '../TemplateGallery/Needs': needs })
  const place = (label, scope) => {
    const h = mount(NeedsCard, { needs: [{ kind: 'tracker', label, why: '' }], scope, runs: 'computer', disabled: false, note: '', onCheck() {} })
    all(h.tree, 'Button', /^Connect$/)[0].props.onClick({ type: 'click' })
    return all(h.flush(), 'ConnectDialog')[0].props.place
  }
  for (const scope of [{ workspace_id: 4, box_id: null }, { project_id: 7 }])
    assert.deepEqual(place('Linear', scope), { title: 'Connect a tracker', section: 'sources', projectId: null, tracker: 'Linear' })
  assert.equal(place('GitHub Issues', { workspace_id: 4, box_id: null }).mine, 4)
  assert.deepEqual(place('GitHub Issues', { project_id: 7 }), { title: 'Connect GitHub', section: 'github', projectId: 7 })
})

test('the tracker dialog opens on the named tracker’s own connect, and lists only trackers when none is named', async () => {
  const preset = (id, name, auth_modes) => ({ id, name, auth_modes, search: '', blurb: '' })
  const catalog = { engines: [], presets: [preset('atlassian', 'Jira (Atlassian)', ['oauth']), preset('linear', 'Linear', ['oauth', 'token']), preset('sentry', 'Sentry', ['oauth'])],
    trackers: [{ id: 'github_issues', name: 'GitHub Issues', preset: '', needs: 'github' }, { id: 'jira', name: 'Jira', preset: 'atlassian', needs: 'mcp' },
      { id: 'linear', name: 'Linear', preset: 'linear', needs: 'mcp' }] }
  const TAB = `${DIR}../IntegrationsTab/`
  const registry = await loadTs('../src/providers/registry.ts')
  globalThis.location ??= { search: '', href: 'http://localhost/' }
  const mods = { '../../../services/integrationsCatalog': { fetchIntegrationsCatalog: async () => catalog },
    '../../../services': { devtoolsService: { getMyGithub: async () => ({ state: '' }) } },
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspaceId: () => 4 }, '../../../utils/runnerStatus': { isAppBackendHost: () => true },
    '../../../services/connectionService': { connectionService: { list: async () => [] } }, '../../../providers/registry': registry, '../../../../providers/registry': registry }
  const { default: IntegrationsTab } = await load(`${TAB}index.tsx`, mods)
  const open = async tracker => {
    const h = mount(IntegrationsTab, { projectId: null, isLocal: true, initialSection: 'sources', tracker, scopeName: 'this computer' })
    await h.settle()
    const { type, props } = all(h.tree, 'BrowseDialog')[0]
    const d = mount(type, props)
    await d.settle()
    return { open: props.open, pane: all(d.tree, 'SignInPane')[0]?.props, cards: all(d.tree, 'VendorMark').map(v => v.props.id) }
  }
  const jira = await open('Jira project access')
  assert.deepEqual([jira.open, jira.pane.preset.id, !!jira.pane.tokenOpen], [true, 'atlassian', false])
  assert.equal((await open('Linear')).pane.preset.id, 'linear')
  for (const label of ['', 'Issue tracker', 'Linear or Jira']) {
    const any = await open(label)
    assert.deepEqual([any.open, any.pane, any.cards], [true, undefined, ['atlassian', 'linear']], label)
  }
  assert.equal((await open(undefined)).open, false, 'Integrations itself opens on its list')
})
