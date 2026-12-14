// A mixed workspace page (Agents, Settings › AI providers) shows the team's rows and this
// computer's "just me" rows. The desktop app's own page draws both, the team's read through the
// shell; the hosted page inside the app's window draws the team's and one row back to this
// computer; the web draws the team's alone and never asks "team or just me".
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'team-rows-')), 'teamRows.mjs')
writeFileSync(file, transformSync(readFileSync(join(here, '../src/utils/teamRows.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const T = await import(file)

test('the app page shows both groups and asks; the cloud window links back; the web shows the team alone', () => {
  assert.deepEqual(T.groupsFor('app'), { teamFromShell: true, mine: true, mineLink: false, ask: true })
  assert.deepEqual(T.groupsFor('cloudWindow'), { teamFromShell: false, mine: false, mineLink: true, ask: false })
  assert.deepEqual(T.groupsFor('web'), { teamFromShell: false, mine: false, mineLink: false, ask: false })
})

test('offline, the team group says when it comes back and keeps the reason', () => {
  const s = T.teamState({ signedIn: false, error: 'Can’t reach your Varic server.' }, 'agents')
  assert.equal(s.kind, 'unavailable')
  assert.equal(s.text, 'Team agents appear when you’re back online.')
  assert.equal(s.reason, 'Can’t reach your Varic server.')
  assert.equal(T.teamState(null, 'keys').text, 'Team keys appear when you’re back online.')
})

test('a read in flight, or a sign-in the shell is still showing, draws nothing yet', () => {
  assert.equal(T.teamState(undefined, 'agents').kind, 'loading')
  assert.equal(T.teamState({ signedIn: false }, 'agents').kind, 'loading')
})

test('no shell read at all (a browser on the app backend) hides the team group', () => {
  assert.equal(T.teamState('none', 'agents').kind, 'none')
})

test('a read answers rows for agents and the record for keys', () => {
  assert.deepEqual(T.teamState({ signedIn: true, rows: [{ id: 3, name: 'Triage' }] }, 'agents'),
    { kind: 'ready', rows: [{ id: 3, name: 'Triage' }], data: null })
  const keys = { keys: [{ provider: 'openai', label: 'OpenAI' }], can_edit: true }
  assert.deepEqual(T.teamState({ signedIn: true, data: keys }, 'keys'), { kind: 'ready', rows: [], data: keys })
})

test('team pages open on the Varic server; the cloud window’s link goes to the route that hands back', () => {
  assert.equal(T.teamAgentPath(7), '/devtools?tab=agents&agent=7')
  assert.equal(T.NEW_TEAM_AGENT_PATH, '/devtools?tab=agents&new=team')
  // Team keys are typed on the app's own page now: no hosted add-a-key page to open.
  assert.equal(T.ADD_TEAM_KEY_PATH, undefined)
  assert.equal(T.MINE_PATH.agents, '/devtools?tab=agents')
  assert.equal(T.MINE_PATH.keys, '/devtools?tab=settings&section=providers')
})

test('the hosted page reads what the app asked it to open', () => {
  assert.equal(T.hostedAsk('?tab=agents&new=team').newTeam, true)
  assert.equal(T.hostedAsk('?tab=agents&agent=12').agent, 12)
  assert.equal(T.hostedAsk('?tab=agents&agent=x').agent, null)
  assert.deepEqual(T.hostedAsk('?tab=settings&section=providers&add=team'), { newTeam: false, agent: null, template: null })
  assert.deepEqual(T.hostedAsk(''), { newTeam: false, agent: null, template: null })
  // A ready-made agent's Use, in the cloud from the app: the hosted page opens on its setup.
  assert.equal(T.newTeamAgentPath('pr-reviewer'), '/devtools?tab=agents&new=team&template=pr-reviewer')
  assert.equal(T.newTeamAgentPath(null), T.NEW_TEAM_AGENT_PATH)
  assert.equal(T.hostedAsk('?tab=agents&new=team&template=pr-reviewer').template, 'pr-reviewer')
  assert.equal(T.hostedAsk('?tab=agents&template=pr-reviewer').template, null)
})
