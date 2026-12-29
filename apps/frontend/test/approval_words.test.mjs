// An approval card asks in plain words: the question, why Varic asks, and the exact text's caption.
//
// Run: node --test apps/frontend/test/approval_words.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const { askWords, reasonWords, exactText, alwaysWords } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/approvalWords.ts')

test('a file is named as a person says it, with home as ~', () => {
  const read = askWords('Read', 'file:/Users/sam/Downloads/shot.png', 'outside the working folder')
  assert.deepEqual(read, { question: 'Let the AI read shot.png in ~/Downloads?', reason: 'This is outside the project folder.', caption: 'Full path' })
  assert.equal(askWords('Write', 'file:/tmp/a/b.txt', '').question, 'Let the AI change b.txt in /tmp/a?')
  assert.equal(askWords('edit', 'file:a.txt\nfile:b.txt', '').question, 'Let the AI change 2 files?')
})

test('a command is asked about as a command and shown exactly', () => {
  const said = askWords('Bash', 'mkdir -p /tmp/x && cp a /tmp/x', 'outside the working folder')
  assert.equal(said.question, 'Let the AI run this command?')
  assert.equal(said.caption, 'The command')
  assert.equal(exactText('mkdir -p /tmp/x'), 'mkdir -p /tmp/x')
  assert.equal(exactText('file:/tmp/a.png'), '/tmp/a.png')
})

test('other tools get their own question, and an unknown one a plain fallback', () => {
  assert.equal(askWords('WebFetch', 'https://example.com/a/b', '').question, 'Let the AI open example.com?')
  assert.equal(askWords('mcp__varic__github', 'github: POST /repos/a/b/issues', 'changes something on GitHub').question, 'Let the AI make a change on GitHub?')
  assert.equal(askWords('mcp__varic__schedule_run', 'schedule: repeat daily: x', '').question, 'Let the AI set a repeating schedule?')
  assert.equal(askWords('something_new', 'whatever', '').question, 'Let the AI do this?')
})

test('the reason is a sentence, and how it was decided is never shown', () => {
  assert.equal(reasonWords('deletes files recursively; the decision model was not sure (0.41)'), 'This deletes a folder and everything in it.')
  assert.equal(reasonWords('cannot tell which files this patch changes'), 'Varic could not check what this changes.')
  assert.equal(reasonWords('a reason nobody listed'), 'Varic checks with you before this.')
  assert.equal(reasonWords(), 'Varic checks with you before this.')
})

test('a post names its channel, shows the message as it will read, and "always" is that channel', () => {
  const slack = 'slack: post #alerts\nBackup failed.\n\nfile:/x is missing'
  assert.deepEqual(askWords('mcp__varic__slack_post', slack, 'posts in a channel not on its list'),
    { question: 'Let the AI post in #alerts?', reason: 'This channel isn’t on the agent’s list.', caption: 'The message' })
  assert.match(exactText(slack), /^Backup failed\.\n/)
  assert.equal(askWords('teams_post', 'teams: post Ops › Alerts\nHi', '').question, 'Let the AI post in Ops › Alerts?')
  assert.equal(alwaysWords(['post:slack:#alerts']), 'Always allow posts in #alerts')
  assert.equal(alwaysWords(['post:teams:Ops › Alerts']), 'Always allow posts in Ops › Alerts')
  assert.equal(askWords('slack_watch', 'slack: watch #ops: errors', '').question, 'Let the AI watch a Slack channel?')
})

const { postsLine, postsSaid } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/Inspector/postsLine.ts')

test('Posts to says what happens elsewhere, as Before risky steps has it', () => {
  assert.equal(postsLine({ app: 'slack', id: 'C1', name: 'alerts' }), '#alerts')
  assert.equal(postsLine({ app: 'teams', id: '19:x', name: 'Ops › Alerts' }), 'Ops › Alerts')
  assert.match(postsSaid(0), /^Pick Slack or Teams channels.* asks you first\.$/)
  assert.match(postsSaid(2), /^It posts here without asking\..* asks you first\.$/)
  assert.match(postsSaid(1, 'auto'), /decision model/)
  assert.match(postsSaid(1, 'all'), /any channel without asking/)
})

const { modelChanges } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/turnPresentation.ts')

test('a reply on another model than the one before it is marked, and only that one', () => {
  const turns = [
    { id: 1, usage: { model: 'sonnet' }, settings: { model: '', provider: 'anthropic' } },
    { id: 2, usage: null, settings: {} },
    { id: 3, usage: { model: 'sonnet' }, settings: { model: 'sonnet' } },
    { id: 4, usage: null, settings: { model: 'fable', provider: 'anthropic' } },
    { id: 5, usage: { model: 'fable' }, settings: { model: 'fable' } },
  ]
  assert.deepEqual([...modelChanges(turns)], [[4, { model: 'fable', provider: 'anthropic' }]])
})

test('asked before every change, the card says so and names what "always" allows', () => {
  assert.equal(askWords('Edit', 'file:src/a.py', 'changes a file').reason, 'You are asked before the AI changes a file.')
  assert.equal(askWords('bash', 'pytest -q', 'runs a command').reason, 'You are asked before the AI runs a command.')
  assert.equal(alwaysWords(['edit']), 'Allow all edits')
  assert.equal(alwaysWords(['npm run', 'pytest']), 'Always allow npm run, pytest commands')
  assert.equal(alwaysWords(['server:box']), 'Always allow read-only commands on box')
  assert.equal(alwaysWords(['pytest', 'server:a', 'server:b']), 'Always allow pytest commands and read-only commands on a, b')
  assert.equal(reasonWords('may change something on another computer'), 'This may change something on another computer, over ssh.')
  assert.equal(reasonWords('runs on another computer'), 'This runs on another computer, over ssh.')
  assert.equal(alwaysWords([]), 'Always allow this')
  assert.equal(alwaysWords(), 'Always allow this')
})
