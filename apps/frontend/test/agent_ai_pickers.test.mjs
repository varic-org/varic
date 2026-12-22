// Create via AI, answered in the chat: repos in the agent's own picker, a Slack channel for a
// question or a proposed trigger, and answers drawn back as AI Chat draws them.
// Run: node --test apps/frontend/test/agent_ai_pickers.test.mjs
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const CHAT = `${DIR}../ChatTab/`
globalThis.window ??= globalThis
const store = new Map()
globalThis.sessionStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
beforeEach(() => store.clear())

// Bundled, a memo's inner function takes another name than its export.
const named = (mod, name) => ({ ...mod, [name]: Object.defineProperty(mod[name], 'name', { value: name }) })
const block = named(await load(`${CHAT}QuestionsBlock.tsx`), 'QuestionsBlock')
const needs = await load(`${DIR}TemplateGallery/Needs.tsx`, {
  '../../../../components/ConnectProvider': { useConnectProvider: () => ({ connectAny: async () => true, dialog: null }) },
  '../../../../hooks/useActiveWorkspaceId': { useActiveWorkspaceId: () => 4 } })
const slack = { connection: null, error: '', ready: false, refresh: async () => { slack.reloads.push(true) }, refreshing: false, reloads: [] }
const asks = []
const { ChannelSelect, RefreshChannels, useTriggerSlack } = await load(`${DIR}triggerSlack.tsx`, {
  '../../../services/agentsTriggerService': { agentsTriggerService: { slack: () => new Promise(done => asks.push(done)) } } })
const options = await load(`${DIR}agentOptions.ts`)
const CARD = { '../agentOptions': options, '../RulesCard': await load(`${DIR}RulesCard.tsx`),
  '../Inspector/summary': await load(`${DIR}Inspector/summary.ts`, { '../agentOptions': options }) }
const { Messages } = await load(`${DIR}AiCreate/Messages.tsx`, {
  '../../ChatTab/QuestionsBlock': block, '../../ChatTab/AnswersFoldBack': named(await load(`${CHAT}AnswersFoldBack.tsx`), 'AnswersFoldBack'),
  '../../ChatTab/helpers': await load(`${CHAT}helpers.ts`), '../../ChatTab/messages': await load(`${CHAT}messages.ts`),
  ...CARD, '../TemplateGallery/Needs': needs, '../triggerSlack': { ChannelSelect, RefreshChannels, useTriggerSlack: () => slack },
  '../../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' } })

const SCOPES = [['computer', { workspace_id: 4, box_id: null }], ['cloud', { workspace_id: 4, box_id: 2 }], ['computer', { project_id: 7 }]]
const REPLY = { text: '', raw: 'r', questions: null, draft: null, needs: [], connected: ['github', 'slack'], problems: [], model: 'm' }
const said = more => ({ role: 'assistant', text: 'r', reply: { ...REPLY, ...more } })
const AGENT = { id: 9, name: 'A', instructions: '', model: '', provider: '', effort: '', tools: ['read'], rules: [], approvals: 'ask',
  sources: { ids: null, change: [] }, network: true, sandbox: true, worktree: false, project_id: null, workspace_id: 4 }
const panel = (messages, { repos = [], runs = 'computer', scope = SCOPES[0][1], ...chat } = {}) => {
  const sent = [], picked = [], checks = []
  const h = mount(Messages, { scope, runs, agent: { ...AGENT, repos }, typed: () => false, chat: { messages, channels: {}, triggers: [], made: [], applied: null, outcome: null, busy: false, error: '',
    send: t => sent.push(JSON.parse(t.split('\n')[1]).answers), pickChannel: (...a) => picked.push(a), recheck: () => checks.push(1), ...chat } })
  return { h, sent, picked, checks, one: name => all(h.tree, name)[0] }
}
const open = el => mount(el.type, el.props)
const REPOS = { id: 'q1', text: 'Which repos?', multi: true, kind: 'repos', options: [{ id: 'a', label: 'acme/web', recommended: true, evidence: '' }] }
const CHANNEL = { id: 'q2', text: 'Which channel?', multi: false, kind: 'channel', options: [] }

test('an option the AI recommends says so, with its reason only when there is one', () => {
  const q = { id: 'q1', text: 'When?', multi: false, options: [{ id: 'a', label: 'Daily', recommended: true, evidence: '' },
    { id: 'b', label: 'Hourly', recommended: false, evidence: 'nope' }] }
  const row = open(panel([said({ questions: [q] })]).one('QuestionsBlock'))
  const [a, b] = all(row.tree, 'OptionRow').map(o => all(open(o).tree, 'Text').map(text))
  assert.ok(a.includes('Recommended'))
  assert.equal(b.includes('Recommended'), false)
  const why = all(row.tree, 'OptionRow')[0].props
  const lines = more => all(mount(block.OptionRow, { ...why, option: { ...why.option, ...more } }).tree, 'CardText').length
  assert.deepEqual([lines({}), lines({ evidence: 'You said mornings' })], [1, 2])
})

test('a repos question is the agent’s own repo picker: suggestions on top, the form’s repos picked, every pick sent by name', () => {
  for (const [runs, scope] of SCOPES) {
    const p = panel([said({ questions: [REPOS] })], { repos: ['acme/old'], runs, scope })
    const ask = open(p.one('QuestionsBlock'))
    const pick = () => open(all(ask.tree, 'RepoPick')[0])
    assert.deepEqual([all(pick().tree, 'AgentRepos')[0].props.value, all(pick().tree, 'AgentRepos')[0].props.scope], [['acme/old'], scope])
    assert.deepEqual(all(ask.tree, 'GhostAction').map(text), ['Skip', 'Skip all'], 'no Other…')
    const option = all(pick().tree, 'OptionRow')[0]
    assert.deepEqual([option.props.option.label, option.props.option.recommended, option.props.pressed], ['acme/web', true, false])
    option.props.onPress(); ask.flush()
    assert.deepEqual(all(pick().tree, 'AgentRepos')[0].props.value, ['acme/old', 'acme/web'])
    const many = Array.from({ length: 8 }, (_, i) => `acme/r${i}`)
    all(pick().tree, 'AgentRepos')[0].props.onChange(many); ask.flush()
    all(ask.tree, 'Button', /^Send answers$/)[0].props.onClick()
    assert.deepEqual(p.sent, [[{ id: 'q1', repos: many }]])
  }
})

test('nothing picked is no answer; a skip undone is back on the form’s repos', () => {
  const ask = open(panel([said({ questions: [REPOS] })], { repos: ['acme/old'] }).one('QuestionsBlock'))
  const repos = () => all(open(all(ask.tree, 'RepoPick')[0]).tree, 'AgentRepos')[0].props
  const skip = () => { all(ask.tree, 'GhostAction', /^Skip/)[0].props.onClick(); ask.flush() }
  skip(); assert.deepEqual(repos().value, [])
  skip(); assert.deepEqual(repos().value, ['acme/old'])
  repos().onChange([]); ask.flush()
  assert.equal(all(ask.tree, 'Button', /^Send answers$/)[0].props.disabled, true)
})

test('Connect GitHub from a repos question opens over the chat, and closing it lists the repos again', async () => {
  const p = panel([said({ questions: [REPOS] })])
  const pick = open(all(open(p.one('QuestionsBlock')).tree, 'RepoPick')[0])
  const list = all(pick.tree, 'AgentRepos')[0]
  const gone = []
  const { AgentRepos } = await load(`${DIR}AgentRepos.tsx`, { 'react-router-dom': { useNavigate: () => to => gone.push(to) },
    '../../../services/agentsLocalService': { agentsLocalService: { githubRepos: async () => ({ connected: false, repos: [] }) } } })
  const repos = mount(AgentRepos, list.props)
  await repos.settle()
  all(repos.tree, 'Button', /Connect GitHub/)[0].props.onClick(); pick.flush()
  assert.deepEqual([all(pick.tree, 'ConnectDialog')[0].props.place.section, gone], ['github', []])
  all(pick.tree, 'ConnectDialog')[0].props.onClose(); pick.flush()
  assert.notEqual(all(pick.tree, 'AgentRepos')[0].key, list.key)
  assert.equal(p.checks.length, 1)
  const inspector = mount(AgentRepos, { ...list.props, onConnect: undefined })
  await inspector.settle()
  all(inspector.tree, 'Button', /Connect GitHub/)[0].props.onClick()
  assert.equal(gone.length, 1, 'the inspector’s still goes to Integrations')
})

test('sent answers read as each question with its answer, skipped ones too, from a chat saved before', () => {
  const fence = answers => ({ role: 'user', shown: 'acme/web · x', text: '```varic-answers\n' + JSON.stringify({ answers }) + '\n```' })
  const days = { id: 'q1', text: 'Which days?', multi: true, options: [{ id: 'a', label: 'Mon' }, { id: 'b', label: 'Tue' }] }
  const rows = (questions, answers) => {
    const { tree } = panel([said({ questions }), fence(answers), said({ text: 'ok' })]).h
    assert.doesNotMatch(text(tree), /acme\/web · x/)
    return all(tree, 'AnswersFoldBack')[0].props.rows.map(r => [r.question, r.answer, r.skipped])
  }
  assert.deepEqual(rows([days, { ...days, id: 'q2', text: 'Else?' }], [{ id: 'q1', option: ['a', 'b'] }, { id: 'q2', skip: true }]),
    [['Which days?', 'Mon, Tue', false], ['Else?', 'Skipped', true]])
  assert.deepEqual(rows([days], [{ id: 'q1', option: 'b' }]), [['Which days?', 'Tue', false]])
  assert.deepEqual(rows([days], [{ id: 'q1', other: 'Sundays' }]), [['Which days?', '“Sundays”', false]])
  assert.deepEqual(rows([REPOS, CHANNEL], [{ id: 'q1', repos: ['acme/web', 'acme/x'] }, { id: 'q2', channel: { id: 'C1', name: 'eng' } }]),
    [['Which repos?', 'acme/web, acme/x', false], ['Which channel?', '#eng', false]])
})

const connected = more => Object.assign(slack, { error: '', ready: true, reloads: [], connection: { connected: true, listening: true, reason: '', bot_user: 'helper', channels: [{ id: 'C1', name: 'eng' }], ...more } })

test('a channel question is the Slack channel picker, one pick, sent with its id and name', () => {
  connected()
  for (const [runs, scope] of SCOPES) {
    const p = panel([said({ questions: [CHANNEL] })], { runs, scope })
    const ask = open(p.one('QuestionsBlock'))
    assert.deepEqual(all(ask.tree, 'GhostAction').map(text), ['Skip', 'Skip all'])
    const select = () => open(all(ask.tree, 'ChannelPick')[0])
    const found = open(all(select().tree, 'ChannelSelect')[0]).tree
    found.props.onValueChange('C1'); ask.flush()
    assert.equal(all(select().tree, 'ChannelSelect')[0].props.id, 'C1')
    all(ask.tree, 'Button', /^Send answers$/)[0].props.onClick()
    assert.deepEqual(p.sent, [[{ id: 'q2', channel: { id: 'C1', name: 'eng' } }]])
  }
})

test('without Slack the picker connects it over the chat; with the bot in no channel it says to invite it', () => {
  const draft = { name: 'D', triggers: [{ kind: 'mention', config: {} }] }
  const pick = p => open(open(p.one('DraftCard')).tree && all(open(p.one('DraftCard')).tree, 'ChannelPick')[0])
  connected({ connected: false }); slack.ready = false
  const p = panel([said({ draft })]), off = pick(p)
  all(off.tree, 'Button', /^Connect Slack$/)[0].props.onClick(); off.flush()
  assert.equal(all(off.tree, 'ConnectDialog')[0].props.place.slack, 'computer')
  all(off.tree, 'ConnectDialog')[0].props.onClose()
  assert.deepEqual([slack.reloads, p.checks.length], [[true], 1])
  connected({ channels: [] })
  const none = pick(panel([said({ draft })]))
  assert.match(text(none.tree), /@helper is in no channel yet. Send \/invite @helper/)
  assert.equal(all(none.tree, 'ChannelSelect').length, 0)
  all(open(all(none.tree, 'RefreshChannels')[0]).tree, 'Button')[0].props.onClick()
  assert.deepEqual(slack.reloads, [true])
})

test('Refresh is busy and cannot be pressed again until Slack answers', async () => {
  const Probe = () => { const s = useTriggerSlack(null, 4); return RefreshChannels({ slack: s }) }
  const h = mount(Probe, {})
  const button = () => { h.flush(); return all(h.tree, 'Button')[0].props }
  asks.shift()({ connected: true, listening: true, channels: [] }); await new Promise(setImmediate)
  assert.deepEqual([button().loading, button().disabled], [false, false])
  button().onClick()
  assert.deepEqual([button().loading, button().disabled, asks.length], [true, true, 1])
  asks.shift()({ connected: true, listening: true, channels: [] }); await new Promise(setImmediate)
  assert.deepEqual([button().loading, button().disabled], [false, false])
})

test('the card asks for the channel of each Slack trigger without one, until it is added', () => {
  connected()
  const draft = { name: 'D', triggers: [{ kind: 'mention', config: {} }, { kind: 'match', config: { words: ['down'] } }, { kind: 'watch', config: { prompt: 'alerts' } }, { kind: 'match', config: { words: ['x'], channel_id: 'C1' } }] }
  const rows = (at, chat) => { const c = all(open(at.one('DraftCard')).tree, 'ChannelPick')[0]; return c ? c.props.rows.map(r => [r.label, r.id]) : chat }
  const before = panel([said({ draft })])
  assert.deepEqual(rows(before), [['Channel for @mentions', undefined], ['Channel for messages with “down”', undefined], ['Channel to watch', undefined]])
  const ask = all(open(before.one('DraftCard')).tree, 'ChannelPick')[0].props
  ask.onPick(ask.rows[0].key, { id: 'C1', name: 'eng' })
  assert.deepEqual(before.picked[0][3], { id: 'C1', name: 'eng' })
  const channels = { [ask.rows[0].key]: { id: 'C1', name: 'eng' } }
  assert.deepEqual(rows(panel([said({ draft })], { channels })).map(r => r[1]), ['C1', undefined, undefined], 'still changeable before Apply')
  const after = panel([said({ draft })], { channels, applied: 0 })
  assert.deepEqual(rows(after), [['Channel for messages with “down”', undefined], ['Channel to watch', undefined]])
  assert.doesNotMatch(text(open(after.one('DraftCard')).tree), /add it under Starts when/)
  assert.equal(rows(panel([said({ draft }), said({ draft: { name: 'E' } })]), 'none'), 'none', 'a replaced card asks nothing')
})

/** The chat on a server that keeps its triggers, as `reply` in turn proposes. */
async function live(replies, kept = false) {
  const on = [], log = []
  const { useAiCreate } = await load(`${DIR}AiCreate/useAiCreate.ts`, {
    '../../../../services/agentsDraftService': { agentsDraftService: { turn: async () => ({ ...REPLY, draft: replies.shift() }) } },
    '../../../../services/agentsLocalService': { agentsLocalService: { updateAgent: async () => ({}) } },
    '../../../../services/agentsTriggerService': { agentsTriggerService: {
      list: async () => on.map(t => ({ ...t, agent_id: 9 })),
      create: async t => { log.push(['add', t.config]); if (live.fails) throw new Error(); const row = { id: log.length, kind: t.kind, config: t.config }; on.push(row); return row },
      remove: async id => { log.push(['remove', id]); on.splice(on.findIndex(t => t.id === id), 1) } } },
    '../../../../utils/apiError': { extractError: (e, s) => s } })
  const start = () => mount(useAiCreate, { agent: { id: 9, name: 'A', project_id: null, workspace_id: 4 }, triggers: on, kept, form: () => ({ name: 'N', instructions: '' }),
    onSaved() {}, onTriggersChanged() {}, onFill() {}, onFilled() {} })
  return { start, on, log }
}
const ENG = { id: 'C1', name: 'eng' }
const MENTION = { kind: 'mention', config: { skip_others: true, prompt: 'p' } }
const KEY = '{"kind":"mention","prompt":"p","skip_others":true}#1'
const IN_ENG = { ...MENTION.config, channel_id: 'C1', channel_name: 'eng' }

test('a channel picked before Apply is in the trigger Apply makes, and outlives a reload and a revised draft', async () => {
  const revised = { triggers: [{ kind: 'mention', config: { prompt: 'p', skip_others: true } }] }
  const { start, log } = await live([{ triggers: [MENTION] }, revised, { triggers: [] }], true)
  const h = start()
  h.tree.send('go'); await h.settle()
  await h.tree.pickChannel(1, KEY, MENTION, ENG); h.flush()
  assert.deepEqual(log, [], 'nothing is made before Apply')
  h.unmount()
  const again = start()
  await again.tree.apply(1, false); await again.settle()
  assert.deepEqual(log, [['add', IN_ENG]])
  again.tree.send('shorter'); await again.settle()
  await again.tree.apply(3, false); await again.settle()
  assert.equal(log.length, 1, 'the same trigger stays as it is')
  again.tree.send('no Slack'); await again.settle()
  await again.tree.apply(5, false); await again.settle()
  assert.deepEqual(log[1], ['remove', 1])
})

test('a channel picked after Apply adds the trigger once, as the AI’s; a failure says so and can be tried again', async () => {
  const { start, on, log } = await live([{ triggers: [MENTION] }, { triggers: [] }])
  const h = start()
  h.tree.send('go'); await h.settle()
  await h.tree.apply(1, false); await h.settle()
  assert.deepEqual(log, [])
  live.fails = true
  await h.tree.pickChannel(1, KEY, MENTION, ENG); await h.settle()
  assert.match(h.tree.outcome.error, /Couldn’t add its Slack trigger/)
  assert.deepEqual([h.tree.channels, on], [{}, []])
  live.fails = false; log.length = 0
  await Promise.all([h.tree.pickChannel(1, KEY, MENTION, ENG), h.tree.pickChannel(1, KEY, MENTION, ENG)]); await h.settle()
  await h.tree.pickChannel(1, KEY, MENTION, ENG); await h.settle()
  assert.deepEqual([log, h.tree.outcome.error, h.tree.channels], [[['add', IN_ENG]], '', { [KEY]: ENG }])
  h.tree.send('no Slack'); await h.settle()
  await h.tree.apply(3, false); await h.settle()
  assert.deepEqual([log[1], on], [['remove', 1], []])
})

/** A #rrggbb colour's place on the colour wheel, in degrees. */
const hue = hex => {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16)), max = Math.max(r, g, b), d = max - Math.min(r, g, b)
  return (60 * (max === r ? (g - b) / d : max === g ? 2 + (b - r) / d : 4 + (r - g) / d) + 360) % 360
}

test('Create via AI’s border turns on the app’s own keyframe, still while open or with reduced motion', async () => {
  const { AgentForm } = await load(`${DIR}AgentForm.tsx`, { './AiCreate': { AI_PANEL_ID: 'p' } })
  const button = open => all(mount(AgentForm, { agent: { name: 'A', instructions: '' }, details: false, ai: { open, onToggle() {}, button: {} } }).tree, 'Button', /^Create via AI$/)[0]
  const ring = on => open(all(button(on), 'GradientRing')[0]).tree.props
  const moving = ring(false), still = ring(true)
  assert.match(moving.css['&::before'].animation, /^ui-spin [456]s linear infinite running$/)
  assert.match(still.css['&::before'].animation, / paused$/)
  assert.equal(moving.css['@media (prefers-reduced-motion: reduce)']['&::before'].animation, 'none')
  assert.ok(still.opacity < moving.opacity)
  const { bgImage } = moving._before
  assert.doesNotMatch(bgImage, /#/)
  const { colors } = await load(fileURLToPath(new URL('../../../packages/ui/src/theme/tokens/colors.ts', import.meta.url)), { '@chakra-ui/react': { defineSemanticTokens: { colors: v => v } } })
  const tokens = [...bgImage.matchAll(/--chakra-colors-([\w-]+)\)/g)].map(m => m[1].split('-').reduce((o, k) => o[k], colors).value)
  for (const look of ['_light', '_dark', '_irisLight', '_irisDark']) {
    const hues = tokens.map(v => hue(v[look] ?? v[look === '_irisLight' ? '_light' : '_dark']))
    const apart = hues.filter((h, i) => hues.slice(0, i).every(o => Math.min(Math.abs(h - o), 360 - Math.abs(h - o)) > 25))
    assert.ok(apart.length >= 4, `${look}: ${hues}`)
  }
  assert.equal(button(true).props.bg, 'accent.subtle')
})

test('a chosen repo the agent gets no copy of says so, under the picker', async () => {
  const said = async (value, repos) => {
    const { AgentRepos } = await load(`${DIR}AgentRepos.tsx`, { 'react-router-dom': { useNavigate: () => () => {} },
      '../../../services/agentsLocalService': { agentsLocalService: { githubRepos: async () => ({ connected: true, repos }) } } })
    const h = mount(AgentRepos, { scope: { workspace_id: 4 }, value, onChange() {} })
    await h.settle()
    return text(h.tree)
  }
  const repos = [{ full_name: 'acme/web', clones: true }, { full_name: 'acme/api', clones: false }, { full_name: 'acme/x', clones: false }]
  assert.match(await said(['acme/api'], repos), /acme\/api isn't a project in this workspace.*can't run its code or tests/)
  assert.match(await said(['acme/api', 'acme/x'], repos), /acme\/api, acme\/x aren't projects/)
  assert.doesNotMatch(await said(['acme/web'], repos), /project in this workspace/)
  assert.doesNotMatch(await said([], repos), /project in this workspace/)
})
