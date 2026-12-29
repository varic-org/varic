// Create via AI's card and its Apply: the card says everything Apply saves and what it opens up, a
// Block rule stays until asked away, a long chat is sent in part, and what was applied reaches the
// form whatever its triggers come to.
// Run: node --test apps/frontend/test/agent_ai_apply.test.mjs
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
globalThis.window ??= globalThis
const stores = [new Map(), new Map()]
const [tabStore, everyWindow] = stores.map(m => ({ getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: k => m.delete(k) }))
Object.assign(globalThis, { sessionStorage: tabStore, localStorage: everyWindow })
beforeEach(() => stores.forEach(m => m.clear()))

const options = await load(`${DIR}agentOptions.ts`)
const presentation = await load(`${DIR}triggerPresentation.ts`)
const { cardRows } = await load(`${DIR}AiCreate/cardRows.ts`, { '../agentOptions': options, '../RulesCard': await load(`${DIR}RulesCard.tsx`),
  '../Inspector/postsLine': await load(`${DIR}Inspector/postsLine.ts`),
  '../Inspector/summary': await load(`${DIR}Inspector/summary.ts`, { '../agentOptions': options, '../triggerPresentation': presentation }),
  '../../../../components/ModelPicker/gateway': await loadTs('../src/components/ModelPicker/gateway.ts') })
const { recent } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/AiCreate/recent.ts')

const BLOCK = { pattern: 'git push --force*', action: 'block' }, ALLOW = { pattern: 'npm *', action: 'allow' }, ASK = { pattern: 'rm *', action: 'ask' }
const AGENT = { id: 9, name: 'A', instructions: '', model: 'm', provider: 'p', effort: '', tools: ['read', 'ls', 'find', 'grep'], repos: ['acme/web'],
  rules: [BLOCK], approvals: 'ask', sources: { ids: null, change: [] }, network: true, sandbox: true, worktree: false, project_id: null, workspace_id: 4 }
const row = (label, draft, agent = AGENT) => cardRows(draft, agent, [], []).find(r => r.label === label)

test('the card always says what the agent can touch, its approvals and its rules, with none of them in the draft', () => {
  const closed = { ...AGENT, network: false, sandbox: false, approvals: 'auto' }
  assert.match(row('Can touch', { name: 'D' }, closed).value, /^Can read.*no internet, not sandboxed\.$/)
  assert.match(row('Before risky steps', { name: 'D' }, closed).value, /^Auto\. /)
  assert.equal(row('Command rules', { name: 'D' }).value, 'Block git push --force*')
})

test('the card names what Apply opens up: Allow all, the sandbox off, a Block rule gone, an allow rule', async () => {
  const opens = (label, draft, agent) => row(label, draft, agent).opens
  assert.deepEqual(opens('Before risky steps', { approvals: 'all' }), ['Turns on Allow all'])
  assert.deepEqual(opens('Before risky steps', { approvals: 'all' }, { ...AGENT, approvals: 'all' }), [])
  assert.deepEqual(opens('Can touch', { sandbox: false }), ['Turns the sandbox off'])
  const rules = row('Command rules', { rules: [ALLOW, ASK], unblock: [BLOCK.pattern] })
  assert.deepEqual([rules.opens, rules.changes], [['Removes Block git push --force*', 'Adds Allow npm *'], ['Adds Ask rm *']])
  const { DraftCard } = await load(`${DIR}AiCreate/DraftCard.tsx`)
  const { tree } = mount(DraftCard, { name: 'D', rows: [rules], ready: true, problems: [], hooks: [], onApply() {} })
  const warned = all(tree, 'Flex').filter(n => n.props.color === 'warning.solid')
  assert.deepEqual(warned.map(text), rules.opens)
  assert.equal(all(tree, 'TriangleAlert').length, 2)
})

test('the person’s Block rules stay in what Apply saves, one added since the draft too, until asked away', () => {
  assert.equal(row('Command rules', { rules: [ASK] }).value, 'Block git push --force*, Ask rm *')
  assert.deepEqual(row('Command rules', { rules: [] }).opens, [])
  assert.equal(row('Command rules', { rules: [], unblock: [BLOCK.pattern] }).value, 'None')
})

test('the card says where it posts, and warns of each channel it may now post in unasked', () => {
  const alerts = { app: 'slack', id: 'C1', name: 'alerts' }, ops = { app: 'teams', id: '19:x', name: 'Ops › Alerts' }
  assert.equal(row('Posts to', { name: 'D' }), undefined)
  const both = row('Posts to', { posts_to: [alerts, ops] }, { ...AGENT, posts_to: [alerts] })
  assert.deepEqual([both.value, both.opens, both.changes], ['#alerts, Ops › Alerts', ['Adds Ops › Alerts'], []])
  const none = row('Posts to', { posts_to: [] }, { ...AGENT, posts_to: [alerts] })
  assert.deepEqual([none.value, none.changes], ['Asks each time', ['Removes #alerts']])
})

test('worktree and effort show when they change, and cleared repos read as cleared', () => {
  const inProject = { ...AGENT, project_id: 7 }
  assert.equal(row('Own worktree per chat', { worktree: true }, inProject).value, 'On')
  assert.equal(row('Own worktree per chat', { worktree: false }, inProject), undefined)
  assert.equal(row('Effort', { effort: 'high' }).value, 'High')
  assert.equal(row('Effort', {}), undefined)
  const cleared = row('GitHub repos', { repos: [] })
  assert.deepEqual([cleared.value, cleared.changes], ['None', ['Removes acme/web']])
})

const user = t => ({ role: 'user', text: t, shown: t })
const ai = (t, more = {}) => ({ role: 'assistant', text: t, reply: { draft: null, ...more } })

test('a long chat is sent in part: the first request, the last draft, the channel picked and the newest messages', () => {
  const fence = '```varic-answers\n{"answers":[{"id":"q1","channel":{"id":"C1","name":"eng"}}]}\n```'
  const list = [user('watch my repo'), ai('which channel?'), user(fence), ai('D'.repeat(9000), { draft: { name: 'D' } })]
  for (let i = 0; i < 40; i++) list.push(user(`u${i}`), ai(`a${i}${'x'.repeat(9000)}`))
  list.push(user('last'))
  const sent = recent(list), texts = sent.map(m => m.text)
  assert.ok(sent.length <= 40 && texts.every(t => t.length <= 70_000))
  assert.deepEqual([texts[0], texts[1], texts[2], texts[3], texts.at(-1)], ['watch my repo', 'which channel?', fence, 'D'.repeat(9000), 'last'])
  assert.ok(texts.join('').length < 200_000)
  const short = [user('a'), ai('b'), user('c')]
  assert.deepEqual(recent(short), short.map(({ role, text }) => ({ role, text })))
})

/** The chat with one draft in it, on a server that logs what it is asked, in order. */
async function chat(draft, { on = [], triggers = on, create, log = [] } = {}) {
  const reply = { text: '', raw: 'r', questions: null, draft, needs: [], connected: [], problems: [], model: 'm' }
  const { useAiCreate } = await load(`${DIR}AiCreate/useAiCreate.ts`, {
    '../../../../services/agentsDraftService': { agentsDraftService: { turn: async () => reply } },
    '../../../../services/agentsLocalService': { agentsLocalService: { updateAgent: async (id, patch) => { log.push(['save', patch]); return { ...AGENT, ...patch } } } },
    '../../../../services/agentsTriggerService': { agentsTriggerService: {
      list: async () => on, create: create ?? (async t => { const made = { id: 50, ...t }; on.push(made); log.push(['add', t.kind]); return made }),
      remove: async id => { log.push(['remove', id]); on.splice(on.findIndex(t => t.id === id), 1) } } },
    '../../../../utils/apiError': { extractError: (e, s) => s }, '../triggerPresentation': presentation })
  const props = { agent: AGENT, triggers, kept: true, form: () => ({ name: 'N', instructions: '' }), onSaved() {}, onTriggersChanged() {},
    onFill: v => log.push(['fill', v]), onFilled: s => log.push(['mark', s]) }
  const h = mount(useAiCreate, props)
  h.tree.send('go'); await h.settle()
  return { h, log, on, props }
}
const HOURLY = { kind: 'schedule', config: { prompt: 'p', every: 60 } }

test('a trigger that fails leaves the applied instructions in the form and its sections marked', async () => {
  const { h, log } = await chat({ name: 'Mine', instructions: 'Do it', sandbox: false, triggers: [HOURLY] }, { create: async () => { throw new Error() } })
  await h.tree.apply(1, false); await h.settle()
  assert.match(h.tree.outcome.error, /^Settings saved, but couldn’t add its/)
  assert.deepEqual(log.slice(0, 3).map(l => l[0]), ['save', 'fill', 'mark'])
  assert.deepEqual([log[1][1], log[2][1]], [{ name: 'Mine', instructions: 'Do it' }, ['Can touch']])
  assert.equal(h.tree.applied, null)
})

test('Apply waits until the triggers are read, and says so', async () => {
  const { h, log, props, on } = await chat({ triggers: [HOURLY] }, { on: [{ id: 3, agent_id: 9, enabled: true, ...HOURLY }], triggers: null })
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual(log, [])
  props.triggers = on
  h.render()
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual(log.filter(l => l[0] === 'add'), [], 'the one it has is not made twice')
  const { DraftCard } = await load(`${DIR}AiCreate/DraftCard.tsx`)
  const button = all(mount(DraftCard, { name: 'D', rows: [], ready: false, problems: [], hooks: [], onApply() {} }).tree, 'Button')[0]
  assert.deepEqual([button.props.disabled, text(button)], [true, 'Reading its triggers…'])
})

test('a trigger a person has just changed is theirs at Apply, though the page has not read it yet', async () => {
  const draft = { triggers: [HOURLY] }
  const { h, log, on, props } = await chat(draft)
  await h.tree.apply(1, false); await h.settle()
  assert.equal(on.length, 1)
  props.triggers = structuredClone(on)
  h.render()
  on[0] = { ...on[0], config: { prompt: 'edited', every: 60 } }
  draft.triggers = []  // the next draft starts it no more
  h.tree.send('again'); await h.settle()
  await h.tree.apply(3, false); await h.settle()
  assert.deepEqual(log.filter(l => l[0] === 'remove'), [])
})

const saved = () => JSON.parse(tabStore.getItem('varic.agents.ai.9'))
const DAILY = { kind: 'schedule', config: { prompt: 'q', time: '09:00' } }

test('each trigger waits for Save and start as soon as it is there, whatever comes of the next', async () => {
  const seen = []
  let n = 60
  const { h } = await chat({ triggers: [HOURLY, DAILY] }, { create: async t => {
    if (n > 60) { await h.settle(); seen.push(saved().waiting); throw new Error() }
    return { id: n++, ...t }
  } })
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual([seen, saved().waiting], [[[60]], [60]])
})

test('a trigger of the AI’s edited by hand still waits for Save and start, and is not replaced', async () => {
  const { h, on, log } = await chat({ triggers: [HOURLY] })
  await h.tree.apply(1, false); await h.settle()
  on[0] = { ...on[0], config: { prompt: 'p', every: 30 } }
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual(log.filter(l => l[0] === 'remove'), [])
  assert.ok(saved().waiting.includes(50))
})

test('an Apply tried again after a failure still shows the webhook URL it made the first time', async () => {
  let fail = true
  const on = []
  const { h } = await chat({ triggers: [{ kind: 'webhook', config: { prompt: 'p' } }, DAILY] }, { on, create: async t => {
    if (t.kind === 'schedule' && fail) throw new Error()
    const row = { id: on.length + 70, ...t }
    on.push(row)
    return t.kind === 'webhook' ? { ...row, url: 'https://hook' } : row
  } })
  await h.tree.apply(1, false); await h.settle()
  fail = false
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual(h.tree.outcome, { index: 1, error: '', hooks: ['https://hook'] })
  assert.equal(on.length, 2)
})

test('Apply asks before replacing what was typed since the card was drawn', async () => {
  const { DraftCard } = await load(`${DIR}AiCreate/DraftCard.tsx`)
  let typed = false
  const applied = []
  const h = mount(DraftCard, { name: 'D', rows: [], ready: true, problems: [], hooks: [], typed: () => typed, onApply: k => applied.push(k) })
  typed = true
  all(h.tree, 'Button', /^Apply to form$/)[0].props.onClick()
  assert.match(text(h.flush()), /Replace what you wrote\?/)
  assert.deepEqual(applied, [])
})
