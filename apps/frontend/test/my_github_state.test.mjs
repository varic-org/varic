// My GitHub on this computer says what GitHub said of the token: connected, not reached, or refused.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'

const CARD = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkspaceSettings/MyGitHub.tsx', import.meta.url))
async function card(answer, props = {}) {
  const { MyGitHub } = await load(CARD, { '../../../utils/apiError': { extractError: (_, said) => said }, '../../../services': { devtoolsService: {
    getMyGithub: async () => { if (answer instanceof Error) throw answer; return answer }, removeMyGithub: async () => ({ connected: false, state: '', error: '' }) } } })
  const h = mount(MyGitHub, { workspaceId: 4, ...props })
  await h.settle()
  return h
}
const row = h => all(h.tree, 'Row')[0].props
const pastes = h => all(h.tree, 'PasteLane').length

test('a token GitHub knows reads as connected and nothing else', async () => {
  const h = await card({ connected: true, state: 'valid', error: '' })
  assert.deepEqual([row(h).connected, /checked/i.test(row(h).hint), pastes(h)], [true, false, 0])
})

test('one GitHub could not be asked about says that, never that it needs a project', async () => {
  const h = await card({ connected: true, state: 'unchecked', error: '' })
  assert.match(row(h).hint, /Not checked yet: GitHub could not be reached/)
  assert.doesNotMatch(row(h).hint, /project/)
})

test('a refused token is an error with the field to replace it, not connected', async () => {
  const gone = { connected: true, state: 'expired', error: 'GitHub no longer accepts this credential.' }
  const h = await card(gone)
  assert.deepEqual([row(h).connected, pastes(h)], [false, 1])
  assert.match(text(all(h.tree, 'Text').find(n => n.props.role === 'alert')), /no longer accepts/)
  assert.equal(pastes(await card(gone, { inline: true })), 1)
  all(h.tree, 'Button', /^Remove$/)[0].props.onClick()
  await h.settle()
  assert.deepEqual([row(h).connected, all(h.tree, 'Text').length, pastes(h)], [false, 0, 1])
})

test('GitHub answering that it will not say is told as that, never as not reached', async () => {
  const h = await card({ connected: true, state: 'unchecked', error: 'GitHub answered, but would not say what this token may do.' })
  assert.match(row(h).hint, /Not checked yet: GitHub answered, but would not say/)
  assert.doesNotMatch(row(h).hint, /could not be reached/)
  assert.deepEqual([row(h).connected, pastes(h)], [true, 0])
})

test('a read that failed says so and offers to try again, never that nothing is connected', async () => {
  for (const props of [{}, { inline: true }]) {
    const h = await card(new Error('timeout'), props)
    assert.equal(pastes(h), 0)
    assert.equal(all(h.tree, 'Row').length, 0)
    assert.match(text(all(h.tree, 'Text').find(n => n.props.role === 'alert')), /Could not read whether/)
    assert.equal(all(h.tree, 'Button', /^Try again$/).length, 1)
  }
})

test('Integrations on this computer asks again about a GitHub not checked yet, and shows what it got', async () => {
  const LIST = fileURLToPath(new URL('../src/pages/DevToolsPage/IntegrationsTab/rows.ts', import.meta.url))
  const run = async ({ app = true, state = 'valid', first = 'unchecked' } = {}) => {
    let now = first, asked = 0
    const { listRows } = await load(LIST, {
      '../../../services/connectionService': { connectionService: { list: async () => [{ integration: 'github', health: { state: now } }] } },
      '../../../services': { devtoolsService: { getMyGithub: async id => { asked++; assert.equal(id, 4); now = state; return { state } } } },
      '../../../utils/runnerStatus': { isAppBackendHost: () => app },
      './credentialState': { recordState: c => c.health.state } })
    const shown = []
    await listRows({ workspaceId: 4 }, 4, rows => shown.push(rows[0].health.state))
    return [shown, asked]
  }
  assert.deepEqual(await run(), [['unchecked', 'valid'], 1])
  assert.deepEqual(await run({ state: 'unchecked' }), [['unchecked'], 1])
  assert.deepEqual(await run({ first: 'valid' }), [['valid'], 0])
  assert.deepEqual(await run({ app: false }), [['unchecked'], 0])
})
