// What the wizard's Repository step and project Settings › Repository say, and when the
// wizard lets the person continue. Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const S = await loadTs('../src/pages/ProjectsPage/ProjectModal/repoStep.ts')
const R = await loadTs('../src/pages/DevToolsPage/SettingsTab/repoSection.ts')

const host = (over = {}) => ({
  host: 'github', label: 'GitHub', connected: true, via: 'app', login: 'octocat', connected_by: '',
  state: 'valid', error: '', checked_at: null, repos: [], repos_error: '', can_manage: true, app_available: true, ...over,
})
const repo = (over = {}) => ({ host: 'github', full_name: 'octocat/site', state: 'ok', error: '', checked_at: null, web_url: '', ...over })
const check = (state, full_name = 'octocat/site', error = '') => ({ full_name, state, error })

test('not connected: an admin connects here, anyone else is told to ask an admin', () => {
  assert.equal(S.repoView(host({ connected: false }), false, false), 'connect')
  assert.equal(S.repoView(host({ connected: false, can_manage: false }), false, false), 'ask')
  assert.equal(S.COPY.askAdmin, 'Ask an admin to connect GitHub')
})

test('connected lists; a round trip in flight waits; nothing read yet loads', () => {
  assert.equal(S.repoView(host(), false, false), 'list')
  assert.equal(S.repoView(host(), false, true), 'waiting')
  assert.equal(S.repoView(null, true, false), 'loading')
})

test('the line under the list follows the push check of the repository picked', () => {
  assert.deepEqual(S.checkLine('', null, false), { text: '', tone: 'muted' })
  assert.equal(S.checkLine('octocat/site', null, true).text, 'Checking access to octocat/site…')
  assert.deepEqual(S.checkLine('octocat/site', check('ok'), false), { text: 'Varic can push to octocat/site.', tone: 'ok' })
  const no = 'Varic can’t push to octocat/site. Give the connection write access to it on GitHub.'
  assert.deepEqual(S.checkLine('octocat/site', check('refused', 'octocat/site', no), false), { text: no, tone: 'bad' })
  assert.match(S.checkLine('octocat/site', check('unchecked'), false).text, /^Not checked yet/)
  assert.equal(S.checkLine('octocat/other', check('ok'), false).text, 'Checking access to octocat/other…',
    'an answer about another repository never speaks for this one')
})

test('Continue waits for the check; a refusal blocks, an unreachable GitHub never does', () => {
  assert.equal(S.repoReady('', null, false), false)
  assert.equal(S.repoReady('octocat/site', null, true), false)
  assert.equal(S.repoReady('octocat/site', check('ok'), false), true)
  assert.equal(S.repoReady('octocat/site', check('unchecked'), false), true)
  assert.equal(S.repoReady('octocat/site', check('refused'), false), false)
  assert.equal(S.repoReady('octocat/other', check('ok'), false), false)
})

test('the source line names the host and the account', () => {
  assert.equal(S.fromLine(host()), 'From GitHub · octocat')
  assert.equal(S.fromLine(host({ login: '' })), 'From GitHub')
})

test('Settings › Repository: one sentence per state', () => {
  const now = Date.parse('2026-12-21T12:00:00Z')
  const ok = repo({ checked_at: '2026-12-21T11:59:50Z' })
  assert.deepEqual(R.repoSentence(R.repoRowState(ok, host(), false), ok, false, true, now),
    { text: 'Varic can push here · checked just now', tone: 'ok' })
  const gone = repo({ state: 'refused' })
  assert.equal(R.repoRowState(gone, host(), false), 'gone')
  assert.deepEqual(R.repoSentence('gone', gone, false, true, now), { text: 'Varic can’t reach this repository anymore.', tone: 'bad' })
  assert.equal(R.repoSentence(R.repoRowState(repo({ state: 'unchecked' }), host(), false), null, false, true, now).text, 'Not checked yet')
  assert.equal(R.repoRowState(ok, host(), true), 'checking')
})

test('Settings › Repository: not connected, and no repository yet', () => {
  assert.equal(R.repoRowState(repo(), host({ connected: false }), false), 'unconnected')
  assert.equal(R.repoSentence('unconnected', null, false, true, 0).text, 'GitHub isn’t connected yet.')
  assert.equal(R.repoSentence('unconnected', null, false, false, 0).text, 'Ask an admin to connect GitHub')
  assert.equal(R.repoRowState(repo({ full_name: '', state: '' }), host(), false), 'none')
  assert.match(R.repoSentence('none', null, true, true, 0).text, /^Optional/, 'a local folder project needs none')
  assert.equal(R.repoRowState(null, host(), false), 'loading')
})

test('the footer names where the connection lives', () => {
  assert.equal(R.fromFooter(host()), 'From GitHub (octocat), connected in ')
})

test('a turned-off GitHub offers no list in the wizard and says so in Settings', () => {
  assert.equal(S.repoView(host({ enabled: false }), false, false), 'off')
  assert.equal(R.repoRowState(repo(), host({ enabled: false }), false), 'off')
  assert.equal(R.repoSentence('off', repo(), false, true, 0).text, R.REPO_COPY.off)
})

test('a project whose workspace GitHub is gone reads as not connected, never as checked', () => {
  assert.equal(R.repoRowState(repo({ state: 'unconnected' }), host(), false), 'unconnected')
})

test('a member waiting on an admin is not told they do it themselves', () => {
  assert.equal(S.COPY.askBody, 'An admin connects GitHub once for the whole workspace.')
  assert.doesNotMatch(S.COPY.askBody, /^You/)
})

test('a local project with no repository is told the truth: work stays on this computer', () => {
  assert.equal(R.repoSentence('none', repo({ full_name: '' }), true, true, 0).text, 'Optional. Without one, work stays on this computer.')
})

test('a check that errors blocks Next; only an unreachable GitHub (a served `unchecked`) may go on', async () => {
  const { readFileSync } = await import('node:fs')
  const src = readFileSync(new URL('../src/pages/ProjectsPage/ProjectModal/RepositoryStep.tsx', import.meta.url), 'utf8')
  assert.match(src, /\.catch\(e => \{[\s\S]{0,300}setCheck\(\{ full_name: fullName, state: 'refused', error \}\)/)
  assert.equal(S.repoReady('o/r', { full_name: 'o/r', state: 'refused', error: 'x' }, false), false)
  assert.equal(S.repoReady('o/r', { full_name: 'o/r', state: 'unchecked', error: '' }, false), true)
})
