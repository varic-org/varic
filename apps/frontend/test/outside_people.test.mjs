// Teams & account › Outside people: who asked an agent from Slack, Teams, GitHub or a webhook,
// and which member their runs count under. Admins only; Usage › By person tags them too.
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
const src = (rel) => readFileSync(join(here, '../src', rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const dir = mkdtempSync(join(tmpdir(), 'outside-people-'))
const load = async (rel, name) => {
  const out = join(dir, name)
  const code = transformSync(src(rel), { loader: 'ts', format: 'esm' }).code
  writeFileSync(out, code.replace(/from ["']\.\/personVia["']/, "from './personVia.mjs'"))
  return import(out)
}
const { viaLabel } = await load('utils/personVia.ts', 'personVia.mjs')
const O = await load('utils/outsidePeople.ts', 'outsidePeople.mjs')

test('the channel reads as a word people know; an unknown one is capitalised', () => {
  assert.equal(viaLabel('slack'), 'Slack')
  assert.equal(viaLabel('teams'), 'Teams')
  assert.equal(viaLabel('github'), 'GitHub')
  assert.equal(viaLabel('webhook'), 'Webhook')
  assert.equal(viaLabel('discord'), 'Discord')
  assert.equal(viaLabel(''), '')
})

test('a person is called by name, else email, else as the channel names them', () => {
  assert.equal(O.personName({ name: 'octocat', email: '', via: 'github' }), 'octocat')
  assert.equal(O.personName({ name: '', email: 'ops@acme.com', via: 'webhook' }), 'ops@acme.com')
  assert.equal(O.personName({ name: '', email: '', via: 'teams' }), 'Teams user')
  assert.equal(O.personName({ name: '', email: '', via: 'slack' }), 'Slack user')
})

test('link picks only active members, the email match first, then by name', () => {
  const m = (user_id, username, email, status = 'active') => ({ user_id, username, email, status, joined_at: '' })
  const members = [m(1, 'zed', 'z@acme.com'), m(2, 'amy', 'a@acme.com'), m(3, 'rahul', 'Rahul@acme.com'), m(4, 'sus', 's@acme.com', 'suspended')]
  assert.deepEqual(O.linkCandidates(members, 'rahul@acme.com').map(c => c.user_id), [3, 2, 1])
  assert.deepEqual(O.linkCandidates(members, '').map(c => c.user_id), [2, 3, 1])
})

test('each empty list says why it is empty', () => {
  assert.match(O.emptyCopy('', '').title, /Nobody outside Varic has asked an agent yet/)
  assert.match(O.emptyCopy('', 'no').title, /Everyone here has a Varic account/)
  assert.match(O.emptyCopy('', 'yes').title, /Nobody is linked yet/)
  assert.equal(O.emptyCopy('pri', 'no').title, 'No one matches “pri”.')
})

test('Outside people is a Teams tab after Members, shown to admins only', () => {
  const pane = src('pages/DevToolsPage/TeamTab/TeamsPane.tsx')
  assert.match(pane, /roster\.is_admin \? \['members', 'invitations', 'outside'\] : \['members', 'invitations'\]/)
  assert.match(pane, /outside: 'Outside people'/)
  assert.match(pane, /\{roster\.is_admin && \(\s*<Box\s*role="tabpanel"\s*id="teams-panel-outside"/)
  const shell = src('pages/DevToolsPage/TeamTab/index.tsx')
  assert.doesNotMatch(shell, /'outside'/)
})

test('an unverified webhook caller gets no Link button, only the badge that says why', () => {
  const row = src('pages/DevToolsPage/TeamTab/OutsidePersonRow.tsx')
  assert.match(row, /\) : p\.vouched \? \(\s*<Menu/)
  assert.match(row, /Webhooks don't prove who sent them/)
})

test('Usage › By person tags an outside person with their channel and account state', () => {
  const t = src('pages/DevToolsPage/AgentsLocalTab/UsageView/Tables.tsx')
  assert.match(t, /r\.kind === 'outside' \? <OutsideTag/)
  assert.match(t, /vouched \? 'No account' : 'Not verified'/)
})

test('Outside Varic warns only when members only is chosen and a chat app hides emails', () => {
  assert.deepEqual(O.emailGapLines('anyone', ['slack', 'teams']), [])
  assert.deepEqual(O.emailGapLines('members', []), [])
  const [slack, teams] = O.emailGapLines('members', ['slack', 'teams', 'other'])
  assert.match(slack, /^Slack can't share emails yet — reinstall the Slack app/)
  assert.match(teams, /^Teams can't share emails yet — add the Varic app to Teams again/)
})

test('Outside Varic and Discovery live under Settings › Privacy and save together, read-only for members', () => {
  const pane = src('pages/DevToolsPage/WorkspaceSettings/PrivacySection.tsx')
  assert.match(pane, /<SettingsCard title="Discovery">/)
  assert.match(pane, /<SettingsCard title="Outside Varic">/)
  assert.match(pane, /const next = \{ discoverable, outside_access: outsideAccess \}/)
  assert.match(pane, /patchWorkspace\(workspace\.id, next\)/)
  assert.match(pane, /disabled=\{readOnly \|\| saving\}\s+onChange=\{setDiscoverable\}/)
  assert.match(pane, /disabled=\{readOnly \|\| saving\}\s+onChange=\{\(\) => setOutsideAccess/)
  assert.match(pane, /emailGapLines\(outsideAccess, gaps\)/)
  assert.match(pane, /Who agents answer when someone asks from Slack or Teams\./)
  assert.doesNotMatch(pane, /webhook/i)
  assert.equal(pane.match(/Save changes/g).length, 1)
  const settings = src('pages/DevToolsPage/WorkspaceSettings/index.tsx')
  assert.match(settings, /<PrivacySection key=\{workspace\.id\} workspace=\{workspace\} readOnly=\{!admin\} \/>/)
  assert.match(settings, /\? \['general', 'providers', 'model', 'computer', 'naming', 'about'\] : \['providers', 'model', 'naming', 'privacy',/,
    'a team workspace has Privacy, a Local one does not')
  assert.doesNotMatch(src('pages/DevToolsPage/TeamTab/index.tsx'), /privacy/i)
})
