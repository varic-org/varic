// Microsoft Teams in one place: the rules (`components/TeamsConnect/model.ts`) run as they are, and
// the Integrations row, the dialog (home and setup), the trigger picker and the Agents card RENDERED
// through the real @varic/ui — not connected, waiting, listening, not listening, refused, and a
// personal workspace, where Teams can't be.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { build } = createRequire(import.meta.url)('esbuild')
const UI = join(here, '../../../packages/ui/src')
const TC = join(here, '../src/components/TeamsConnect')
const AGENTS = join(here, '../src/pages/DevToolsPage/AgentsLocalTab')
const out = join(mkdtempSync(join(tmpdir(), 'teams-connect-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { MemoryRouter } from 'react-router-dom'
      import { UIProvider } from '${UI}/provider'
      import { TeamsDialog } from '${TC}/TeamsDialog'
      import { TeamsSetup } from '${TC}/TeamsSetup'
      import { TeamsSlot } from '${TC}/TeamsSlot'
      import { ChannelSelect } from '${AGENTS}/triggerSlack'
      import { TriggerConnections } from '${AGENTS}/TriggerConnections'
      export * as model from '${TC}/model'
      const wrap = el => renderToStaticMarkup(h(UIProvider, null, h(MemoryRouter, null, el)))
      export const dialog = p => wrap(h(TeamsDialog, p))
      export const setup = p => wrap(h(TeamsSetup, p))
      export const slot = p => wrap(h(TeamsSlot, p))
      export const picker = p => wrap(h(ChannelSelect, p))
      export const card = () => wrap(h(TriggerConnections, { scope: { workspace_id: 1 } }))
    `,
    resolveDir: here,
    loader: 'tsx',
  },
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  jsx: 'automatic',
  loader: { '.css': 'empty', '.svg': 'empty', '.png': 'empty' },
  logLevel: 'silent',
  define: { 'process.env.NODE_ENV': '"production"' },
  alias: { '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui': `${UI}/index.ts` },
  plugins: [{
    // No network: the statuses are handed in by the test (effects never run here).
    name: 'stub-chat-io',
    setup(b) {
      b.onResolve({ filter: /services\/(agentsTriggerService|connectionService)$|\/useSlack$|\/useTeams$/ }, a => ({ path: a.path.split('/').pop(), namespace: 'stub' }))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, a => ({
        loader: 'js',
        contents: a.path === 'useSlack'
          ? 'export const useSlackKinds = () => globalThis.__slack; export const pageHandle = () => "varic"'
          : a.path === 'useTeams'
            ? 'export const useTeamsStatus = () => ({ status: globalThis.__teams, error: "", setStatus() {}, load() {} }); export const downloadTeamsApp = async () => {}'
            : 'export const agentsTriggerService = {}; export const connectionService = {}',
      }))
    },
  }],
})
const { model, dialog, setup, slot, picker, card } = createRequire(import.meta.url)(out)

const EP = 'https://app.example/api/agents/teams/messages/'
const teams = (extra = {}) => ({
  endpoint: EP, available: true, unavailable_reason: '', connected: true, listening: true, waiting: false, reason: '',
  app_id: '11111111-1111-1111-1111-111111111111', tenant_id: '22222222-2222-2222-2222-222222222222', bot_name: 'Varic',
  teams: [{ id: '19:eng@thread.tacv2', name: 'Engineering' }], heard_at: '2026-12-24T10:00:00Z', ...extra,
})
const none = extra => teams({ connected: false, listening: false, app_id: '', tenant_id: '', teams: [], heard_at: '', ...extra })
const text = html => html.replace(/<style[^>]*>[\s\S]*?<\/style>/g, ' ').replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, '\'').replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ')
const noop = () => {}
const G1 = '33333333-3333-3333-3333-333333333333', G2 = '44444444-4444-4444-4444-444444444444'

test('the three values check themselves while pasting, in Azure’s words', () => {
  assert.equal(model.appIdCheck('', '').tone, 'hint')
  assert.equal(model.appIdCheck(G1, G2).tone, 'ok')
  assert.match(model.appIdCheck(G1, G1).text, /That’s the tenant ID/)
  assert.match(model.tenantCheck(G1, G1).text, /That’s the App ID/)
  assert.match(model.appIdCheck('abc', '').text, /8-4-4-4-12/)
  assert.match(model.secretCheck(G1).text, /That’s the Secret ID — copy the Value column instead/)
  assert.equal(model.secretCheck('x'.repeat(40)).tone, 'ok')
  assert.match(model.secretCheck('short').text, /too short/)
  assert.equal(model.saveHint('', '', ''), 'Finish the steps to connect')
  assert.equal(model.saveHint(G1, '', ''), 'All three need to look right')
  assert.equal(model.saveHint(G1, G2, 'x'.repeat(40)), '')
})

test('the row: one sentence, one action; a personal workspace gets the reason and no action', () => {
  assert.deepEqual(model.rowSummary(none()), { sentence: 'Not connected', tone: 'muted', action: 'Connect Teams' })
  assert.deepEqual(model.rowSummary(teams({ listening: false, waiting: true, reason: 'w' })), { sentence: 'Team · Waiting for Teams', tone: 'muted', action: 'Manage' })
  assert.deepEqual(model.rowSummary(teams()), { sentence: 'Team · Engineering · Listening', tone: 'ok', action: 'Manage' })
  assert.deepEqual(model.rowSummary(teams({ listening: false, reason: 'Secret expired.' })), { sentence: 'Team · Not listening — Secret expired.', tone: 'bad', action: 'Fix' })
  assert.deepEqual(model.rowSummary(none({ available: false })), { sentence: 'Teams needs a server it can reach — use a Cloud workspace.', tone: 'muted', action: null })

  globalThis.__teams = none({ available: false })
  const off = text(slot({ scope: { workspace_id: 1 }, solid: true }))
  assert.match(off, /Microsoft Teams Teams needs a server it can reach — use a Cloud workspace\./)
  assert.doesNotMatch(off, /Connect Teams|Set up/)
  globalThis.__teams = none()
  assert.match(text(slot({ scope: { workspace_id: 1 }, solid: true })), /Microsoft Teams Not connected Connect Teams/)
})

test('the badge: Waiting for Teams until Teams really calls, never a red Not listening', () => {
  assert.deepEqual(model.badge(none()), { label: 'Not connected', tone: 'neutral' })
  assert.deepEqual(model.badge(teams({ listening: false, waiting: true })), { label: 'Waiting for Teams', tone: 'neutral' })
  assert.deepEqual(model.badge(teams()), { label: 'Listening', tone: 'success' })
  assert.deepEqual(model.badge(teams({ listening: false, reason: 'x' })), { label: 'Not listening', tone: 'danger' })
})

test('the dialog home, each state', () => {
  const base = { open: true, onClose: noop, scope: { workspace_id: 1 }, onChanged: noop }
  const empty = text(dialog({ ...base, status: none() }))
  assert.match(empty, /Microsoft Teams ✕ Mention Varic in a Teams channel to start an agent\./)
  assert.match(empty, /Team Not connected For your team · always on · used by Team agents Set up your Teams bot About 5 minutes/)
  assert.match(empty, /What Varic can read/)
  assert.match(empty, /Who does this\? Someone who can create app registrations in Microsoft Entra.*Send these steps to your IT admin/)

  const waiting = text(dialog({ ...base, status: teams({ listening: false, waiting: true, teams: [], reason: 'w' }) }))
  assert.match(waiting, /Waiting for Teams .*Add Varic to a team in Teams\. Already added\? Check the messaging endpoint in Azure matches step 1\. Download Teams app Show setup/)
  assert.doesNotMatch(waiting, /Who does this/)

  const on = text(dialog({ ...base, status: teams() }))
  assert.match(on, /Listening/)
  assert.match(on, /Microsoft tenant 22222222-2222-2222-2222-222222222222 Bot Your own bot Lives On the Varic server · always on Serves Team agents In teams Engineering/)
  assert.match(on, /Add Varic to another team In Teams: open the team › ⋯ › Manage team › Apps › Get more apps › Varic › Add\./)
  assert.match(on, /Reconnect Disconnect/)

  const broken = text(dialog({ ...base, status: teams({ listening: false, reason: 'This client secret has expired.' }) }))
  assert.match(broken, /Not listening This client secret has expired\. Reconnect/)

  const personal = text(dialog({ ...base, status: none({ available: false }) }))
  assert.match(personal, /Teams needs a server it can reach — use a Cloud workspace\./)
  assert.doesNotMatch(personal, /Set up your Teams bot|Who does this/)
})

test('setup: four steps, the endpoint to copy, the three fields, step 4 locked until a save', () => {
  const base = { scope: { workspace_id: 1 }, onBack: noop, onSaved: noop }
  const first = setup({ ...base, status: none() })
  const t = text(first)
  assert.match(t, /Microsoft Teams Team connection For your team · always on · used by Team agents · about 5 minutes/)
  assert.match(t, /Create the bot in Azure .*Give Azure this messaging endpoint\. https:\/\/app\.example\/api\/agents\/teams\/messages\/ Copy portal\.azure\.com/)
  assert.match(first, /aria-label="Copy messaging endpoint"/)
  assert.match(t, /2 Turn on the Teams channel 3 Paste the bot’s IDs 4 Add Varic to Teams/)
  assert.match(t, /Finish the steps to connect Cancel Save and connect/)
  assert.match(first, /aria-controls="teams-step-4"[^>]*disabled|disabled[^>]*aria-controls="teams-step-4"/)

  const paste = text(setup({ ...base, status: none(), start: 3 }))
  assert.match(paste, /App ID .*Application \(client\) ID on Overview Tenant ID .*Directory \(tenant\) ID on Overview/)
  assert.match(paste, /Client secret .*Certificates & secrets › New client secret › copy Value/)

  const after = text(setup({ ...base, status: teams({ listening: false, waiting: true }), start: 4 }))
  assert.match(after, /Varic built a Teams app for your bot\. .*Download Teams app .*varic-teams\.zip/)
  assert.match(after, /Saved · Microsoft accepted the bot Done/)
  assert.doesNotMatch(after, /Save and connect/)
})

test('a refusal names what to fix: the field for app_id/tenant_id/secret, else the plain reason', () => {
  assert.equal(model.errorCopy({ code: 'secret', detail: 'd', microsoft: '' }).field, 'secret')
  assert.equal(model.errorCopy({ code: 'app_id', detail: 'd', microsoft: '' }).field, 'app_id')
  assert.equal(model.errorCopy({ code: 'tenant_id', detail: 'd', microsoft: '' }).field, 'tenant_id')
  const taken = model.errorCopy({ code: 'taken', detail: 'This Teams bot is already connected to another Varic workspace.', microsoft: '' })
  assert.equal(taken.field, undefined)
  assert.match(taken.what, /already connected to another Varic workspace/)
  assert.match(model.errorCopy({ code: 'other_tenant', detail: '', microsoft: '' }).what, /another Microsoft tenant/)
  assert.match(model.errorCopy({ code: 'workspace', detail: '', microsoft: '' }).what, /Cloud workspace/)
})

test('one picker: Anywhere, Slack’s channels, then each team’s General', () => {
  const slack = { connected: true, listening: true, channels: [{ id: 'C1', name: 'support' }] }
  const html = picker({ connection: slack, ready: true, teams: teams(), bot: 'varic', onChange: noop })
  assert.doesNotMatch(html, /disabled=""/)
  assert.equal(model.isTeamsChannel('19:eng@thread.tacv2'), true)
  assert.equal(model.isTeamsChannel('C1'), false)
  const chosen = picker({ connection: null, ready: false, teams: teams(), bot: 'varic', id: '19:eng@thread.tacv2', name: 'Engineering › General', onChange: noop })
  assert.match(chosen, /General/)
  assert.doesNotMatch(chosen, /disabled=""/)
  assert.match(picker({ connection: null, ready: false, teams: null, bot: 'varic', onChange: noop }), /Connect Slack first/)
})

test('the trigger line follows a Teams channel’s connection', () => {
  assert.deepEqual(model.triggerUse(teams()), { tone: 'ok', title: 'Uses Teams · Team connection (always on)', sub: 'Engineering · Your own bot · Listening' })
  assert.equal(model.triggerUse(none()).title, 'No Teams connection for your team yet')
  assert.equal(model.triggerUse(teams({ listening: false, reason: 'r' })).tone, 'bad')
})

test('Agents › Connections lists Teams only where the workspace can have it', () => {
  globalThis.__slack = { shown: [{ kind: 'cloud', manage: true }], statusOf: () => null, error: '' }
  globalThis.__teams = teams()
  const t = text(card())
  assert.match(t, /Mention the Varic bot in Slack or Teams to start an agent\. Both are set up in Integrations\./)
  assert.match(t, /Microsoft Teams Your team’s agents use this connection\. Manage in Integrations Team Engineering · Your own bot · serves Team agents Listening/)
  globalThis.__teams = none({ available: false })
  assert.doesNotMatch(text(card()), /Teams/)
})

test('the admin steps carry the endpoint and never ask for the secret in chat', () => {
  const s = model.adminSteps(EP)
  assert.match(s, new RegExp(`Messaging endpoint → paste: ${EP.replace(/[./]/g, '\\$&')}`))
  assert.match(s, /Don’t send the secret in chat/)
})
