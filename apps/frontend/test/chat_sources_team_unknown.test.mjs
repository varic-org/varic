// A conversation narrowed to the team's GitHub keeps it while the desktop app does not yet know
// (or failed to read) whether the team offers one: the turn still names it, and a tick made
// meanwhile does not store the list without it. Once the team's answer is in, an id that is no
// longer offered is dropped like any other.
//
// Run: node --test apps/frontend/test/chat_sources_team_unknown.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const CHAT = fileURLToPath(new URL('../src/pages/DevToolsPage/ChatTab/', import.meta.url))
const logs = { id: 1, integration: 'http', name: 'logs', enabled: true, public_config: { transport: 'http', url: 'https://logs.example.test/v1' } }
const TEAM = { id: 'team-12', name: 'GitHub', usable: true }
const stored = [{ id: 'c1', sources: ['1', 'team-12'] }]

async function picker({ app = true, team }) {
  const saved = []
  const { useChatSources } = await load(`${CHAT}sourcesState.ts`, {
    '../../../services/connectionService': { connectionService: { list: async () => [logs] } },
    '../../../services': { devtoolsService: {
      thisComputer: () => team(),
      chatProjects: async () => ({ projects: [], unreached: '' }),
      setConversationSources: async (id, ids) => { saved.push(ids) },
    } },
    '../../../utils/isSource': await loadTs('../src/utils/isSource.ts'),
    '../../../utils/runnerStatus': { isAppBackendHost: () => app },
    '../../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
  })
  const h = mount(() => useChatSources({ scope: 3, conversationId: 'c1', conversations: stored }))
  await h.settle()
  return { get s() { return h.tree }, saved, settle: () => h.settle(), flush: () => h.flush() }
}

test('the team’s answer has not landed: the turn still names the team’s GitHub, and a tick keeps it', async () => {
  let land
  const p = await picker({ team: () => new Promise(resolve => { land = resolve }) })
  assert.deepEqual(p.s.sentSources, ['1', 'team-12'])
  p.s.setSelected(p.s.selected.filter(id => id !== '1')); p.flush()
  assert.deepEqual(p.saved, [['team-12']])
  land({ team: { github: TEAM }, workspace: { name: 'Acme' } }); await p.settle()
  assert.deepEqual(p.s.sentSources, ['team-12'])
  assert.ok(p.s.sources.some(s => s.id === 'team-12'))
})

test('the read failed: the stored narrowing is not cut down on a guess', async () => {
  const p = await picker({ team: () => Promise.reject(new Error('down')) })
  assert.deepEqual(p.s.sentSources, ['1', 'team-12'])
})

test('the team answered and offers no GitHub: its id goes like any row that is gone', async () => {
  const p = await picker({ team: async () => ({ team: { github: null }, workspace: { name: 'Acme' } }) })
  assert.deepEqual(p.s.sentSources, ['1'])
})

test('outside the desktop app there is no team row to wait for', async () => {
  const p = await picker({ app: false, team: () => new Promise(() => {}) })
  assert.deepEqual(p.s.sentSources, ['1'])
})
