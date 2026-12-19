// Slack in one place: the rules (`components/SlackConnect/model.ts`) run as they are, and every
// branch of the dialog, the Agents card and the trigger form's line RENDERED through the real
// @varic/ui — Cloud and This computer, Add to Slack on and off, web and desktop, connected,
// not listening, refused.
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
const SC = join(here, '../src/components/SlackConnect')
const AGENTS = join(here, '../src/pages/DevToolsPage/AgentsLocalTab')
const out = join(mkdtempSync(join(tmpdir(), 'slack-connect-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { MemoryRouter } from 'react-router-dom'
      import { UIProvider } from '${UI}/provider'
      import { KindSection } from '${SC}/KindSection'
      import { SlackDialog } from '${SC}/SlackDialog'
      import { OwnApp } from '${SC}/OwnApp'
      import { TriggerSlackUse } from '${SC}/TriggerSlackUse'
      import { TriggerConnections } from '${AGENTS}/TriggerConnections'
      export * as model from '${SC}/model'
      const wrap = el => renderToStaticMarkup(h(UIProvider, null, h(MemoryRouter, null, el)))
      export const section = p => wrap(h(KindSection, p))
      export const dialog = p => wrap(h(SlackDialog, p))
      export const own = p => wrap(h(OwnApp, p))
      export const uses = p => wrap(h(TriggerSlackUse, p))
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
    // No network, and the Agents card's kinds handed in by the test (effects never run here).
    name: 'stub-slack-io',
    setup(b) {
      b.onResolve({ filter: /services\/(agentsTriggerService|connectionService)$|\/useSlack$/ }, a => ({ path: a.path.split('/').pop(), namespace: 'stub' }))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, a => ({
        loader: 'js',
        contents: a.path === 'useSlack'
          ? 'export const useSlackKinds = () => globalThis.__slack; export const pageHandle = () => "varic"'
          : 'export const agentsTriggerService = {}; export const connectionService = {}',
      }))
    },
  }],
})
const { model, section, dialog, own, uses, card } = createRequire(import.meta.url)(out)

const conn = (kind, extra = {}) => ({
  kind, oauth_available: true, connected: true, listening: true, reason: '', team: 'Acme', bot_user: '',
  via: 'own', approvers: [], channels: [], missing_channels: [], ...extra,
})
const text = html => html.replace(/<style[^>]*>[\s\S]*?<\/style>/g, ' ').replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, '\'').replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ')
const noop = () => {}
const sectionProps = (o = {}) => ({
  kind: 'cloud', manage: true, status: null, scope: { workspace_id: 1 }, oauthAvailable: true, oauthWait: false, oauthError: '',
  onAddToSlack: noop, onCancelOAuth: noop, onOwn: noop, onChanged: noop, onElsewhere: noop, ...o,
})

// ── the rules ─────────────────────────────────────────────────────────────────────

test('the web manages Cloud only, the desktop This computer, each with a door to the other', () => {
  assert.deepEqual(model.kindsFor('web'), { shown: [{ kind: 'cloud', manage: true }], note: model.WEB_NOTE })
  assert.deepEqual(model.kindsFor('cloudWindow').shown, [{ kind: 'cloud', manage: true }, { kind: 'computer', manage: false }])
  assert.deepEqual(model.kindsFor('desktop').shown, [{ kind: 'computer', manage: true }])
  assert.deepEqual(model.kindsFor('desktop', true).shown, [{ kind: 'cloud', manage: false }, { kind: 'computer', manage: true }])
})

test('an older desktop shell, which cannot open This computer’s page, is offered no door to it', () => {
  assert.deepEqual(model.kindsFor('cloudWindow', false, false), { shown: [{ kind: 'cloud', manage: true }], note: model.UPDATE_NOTE })
})

test('token checks name the exact fix while pasting', () => {
  assert.equal(model.botCheck('').tone, 'hint')
  assert.equal(model.botCheck(' xoxb-1 ').tone, 'ok')
  assert.match(model.botCheck('xoxp-1').text, /user token/)
  assert.match(model.botCheck('xapp-1').text, /step 4/)
  assert.equal(model.appCheck('xapp-1').tone, 'ok')
  assert.match(model.appCheck('xoxb-1').text, /step 3/)
  assert.equal(model.saveHint('', ''), 'Finish the steps to connect')
  assert.equal(model.saveHint('xoxb-1', 'nope'), 'Both tokens need to look right')
  assert.equal(model.saveHint('xoxb-1', 'xapp-1'), '')
})

test('a refusal maps to one case, one fix and the step to go back to', () => {
  assert.equal(model.errorCase('bot_token'), 'rejected')
  assert.equal(model.errorCopy('rejected').step, 3)
  assert.equal(model.errorCase('app_token'), 'appscope')
  assert.equal(model.errorCopy('appscope').step, 4)
  assert.match(model.errorCopy('scopes').fix, /Reinstall to Workspace/)
  assert.match(model.errorCopy(model.errorCase('taken'), 'Acme').what, /^Acme is already connected/)
  assert.equal(model.errorCase('other_team'), 'other')
  assert.equal(model.errorCase('app_taken'), 'apptaken')
  assert.match(model.errorCopy('apptaken').fix, /separate app/)
  assert.match(model.forcedHelp('rejected', 'bot'), /paste it again/)
  assert.equal(model.forcedHelp('rejected', 'app'), '')
})

test('Connected means listening: the badge, the row and the read-only line say which', () => {
  assert.equal(model.badge(null).label, 'Not connected')
  assert.equal(model.badge(conn('cloud')).label, 'Listening')
  assert.deepEqual(model.badge(conn('cloud', { listening: false, reason: 'x' })), { label: 'Not listening', tone: 'danger' })
  assert.deepEqual(model.rowSummary([{ kind: 'cloud', status: null }]), { sentence: 'Not connected', tone: 'muted', action: 'Connect Slack' })
  assert.deepEqual(model.rowSummary([{ kind: 'cloud', status: conn('cloud') }, { kind: 'computer', status: conn('computer') }]),
    { sentence: 'Cloud and This computer · Acme · Listening', tone: 'ok', action: 'Manage' })
  const broken = model.rowSummary([{ kind: 'cloud', status: conn('cloud') }, { kind: 'computer', status: conn('computer', { listening: false, reason: 'Slack revoked the app-level token.' }) }])
  assert.deepEqual(broken, { sentence: 'This computer · Not listening — Slack revoked the app-level token.', tone: 'bad', action: 'Fix' })
  assert.equal(model.readOnlyLine('cloud', conn('cloud', { via: 'varic' })), 'Acme · Varic’s app · serves Cloud agents')
  assert.equal(model.appLabel(conn('cloud', { via: 'bot_only' })), 'A bot token only')
  assert.equal(model.handle(null, 'computer'), 'varic-local')
  assert.equal(model.handle(conn('cloud', { bot_user: 'acme-bot' }), 'cloud'), 'acme-bot')
})

test('the trigger form names the connection its kind uses, or the way to Integrations', () => {
  assert.equal(model.triggerUse('cloud', conn('cloud')).title, 'Uses Slack · Cloud connection (always on)')
  assert.equal(model.triggerUse('computer', conn('computer')).title, 'Uses Slack · This computer connection — works while this app is open')
  const none = model.triggerUse('computer', null)
  assert.equal(none.tone, 'warn')
  assert.equal(none.link, 'Connect Slack for this computer in Integrations')
  assert.equal(model.triggerUse('cloud', conn('cloud', { listening: false, reason: 'gone' })).link, 'Fix in Integrations')
  assert.equal(model.integrationsPath('cloud'), '/devtools?tab=integrations&section=slack')
  assert.equal(model.integrationsPath('computer'), '/devtools?tab=integrations&section=slack-computer')
})

test('the admin steps use Slack’s own labels, carry the manifest and never ask for tokens in chat', () => {
  const s = model.adminSteps('computer', '{"x":1}')
  assert.match(s, /Create New App → Paste a manifest/)
  assert.match(s, /This computer › Set up your own Slack app\./)  // the button's own words
  assert.match(model.adminSteps('cloud', ''), /Cloud › Use your own Slack app\./)
  assert.match(s, /This computer connection/)
  assert.match(s, /connections:write/)
  assert.match(s, /Don’t send tokens in chat/)
  assert.ok(s.endsWith('{"x":1}'))
})

// ── the dialog's sections ──────────────────────────────────────────────────────────

test('Cloud, not connected: Add to Slack when the server has it, else your own app with the reason', () => {
  const on = text(section(sectionProps()))
  assert.match(on, /Add to Slack/)
  assert.match(on, /Use your own Slack app/)
  const off = text(section(sectionProps({ oauthAvailable: false })))
  assert.doesNotMatch(off, /Add to Slack opens/)
  assert.match(off, /Add to Slack isn’t set up on this server/)
  assert.match(off, /Not connected/)
})

test('Cloud, waiting for Add to Slack, and a workspace taken elsewhere', () => {
  assert.match(text(section(sectionProps({ oauthWait: true }))), /Waiting for Slack .*Finish in your browser/)
  const taken = section(sectionProps({ oauthError: 'This Slack workspace is already connected to another Varic workspace.' }))
  assert.match(taken, /role="alert"/)
  assert.match(text(taken), /A Slack workspace connects to one Varic workspace/)
})

test('This computer always says it works only while the app is open, and uses your own app', () => {
  const t = text(section(sectionProps({ kind: 'computer' })))
  assert.match(t, /Works only while this app is open on this computer\./)
  assert.match(t, /Set up your own Slack app/)
  assert.doesNotMatch(t, /Add to Slack/)
  assert.match(text(section(sectionProps({ kind: 'computer', status: conn('computer') }))), /Works only while this app is open/)
})

test('connected: the facts, the /invite line, Advanced and Disconnect — never allowed channels', () => {
  const t = text(section(sectionProps({ kind: 'computer', status: conn('computer', { missing_channels: [{ id: 'C9', name: 'ops' }] }) })))
  assert.match(t, /Listening/)
  assert.match(t, /Slack workspace Acme/)
  assert.match(t, /Your own app/)
  assert.match(t, /\/invite @varic-local/)
  assert.match(t, /Not in #ops yet/)
  assert.match(t, /Advanced/)
  assert.match(t, /Disconnect/)
  assert.doesNotMatch(t, /[Aa]llowed channels/)
})

test('not listening says why and puts Reconnect first; a shared connection cannot be disconnected here', () => {
  const broken = section(sectionProps({ status: conn('cloud', { listening: false, reason: 'Slack revoked Varic’s access.' }) }))
  assert.match(broken, /role="alert"/)
  assert.match(text(broken), /Not listening — Slack revoked Varic’s access\. .*Reconnect/)
  assert.doesNotMatch(text(broken), /\/invite/)
  const shared = text(section(sectionProps({ status: conn('cloud', { shared_from: 'Alpha' }) })))
  assert.match(shared, /Shared from Alpha/)
  assert.doesNotMatch(shared, /Disconnect|Advanced/)
})

test('a kind this page does not manage is a door: the desktop’s Cloud, the server’s This computer', () => {
  assert.match(text(section(sectionProps({ manage: false, status: conn('cloud', { via: 'varic' }) }))), /Acme · Varic’s app · serves Cloud agents .*Manage Cloud/)
  assert.match(text(section(sectionProps({ manage: false, status: 'unread' }))), /Couldn’t read it from here/)
  const door = text(section(sectionProps({ kind: 'computer', manage: false, status: 'unread' })))
  // The server cannot see the laptop's connection: it never claims there is none to set up.
  assert.match(door, /Open in this app/)
  assert.doesNotMatch(door, /Couldn’t read|Set up/)
  assert.match(text(section(sectionProps({ kind: 'computer', manage: false, status: null }))), /Set up in this app/)
  assert.match(text(section(sectionProps({ kind: 'computer', manage: false, status: conn('computer') }))), /Manage in this app/)
})

// ── the dialog ─────────────────────────────────────────────────────────────────────

const dialogProps = (o = {}) => ({
  open: true, onClose: noop, scope: { workspace_id: 1 }, shown: model.kindsFor('web').shown, note: model.WEB_NOTE,
  status: null, other: 'unread', onChanged: noop, start: null, ...o,
})

test('the web dialog: Cloud only, one line saying where This computer lives, who does this', () => {
  const t = text(dialog(dialogProps()))
  assert.match(t, /Mention the Varic bot in Slack to start an agent\./)
  assert.match(t, /Slack for just your computer is set up in the Varic desktop app\./)
  assert.doesNotMatch(t, /Which one do I need\?/)
  assert.match(t, /Who does this\?.*Send these steps to your Slack admin/)
})

test('the desktop dialog: which one do I need, both kinds, and no who-does-this once connected', () => {
  const both = dialogProps({ shown: model.kindsFor('desktop', true).shown, note: '', status: null, other: conn('cloud', { via: 'varic' }) })
  const t = text(dialog(both))
  assert.match(t, /Which one do I need\?.*Your team.*Only you.*Always on.*While this app is open/)
  assert.match(t, /Cloud .*This computer/)
  assert.doesNotMatch(t, /desktop app\./)
  const done = text(dialog({ ...both, status: conn('computer') }))
  assert.doesNotMatch(done, /Who does this\?/)
})

test('the dialog always shows its own close', () => {
  assert.match(dialog(dialogProps()), /<button[^>]*aria-label="Close"/)
})

// ── your own app ────────────────────────────────────────────────────────────────────

test('your own app opens on step 1 with the manifest; a Reconnect opens on the bot token', () => {
  const first = text(own({ kind: 'cloud', scope: { workspace_id: 1 }, onBack: noop, onConnected: noop }))
  assert.match(first, /Create New App › Paste a manifest/)
  assert.match(first, /Copy manifest/)
  assert.match(first, /Finish the steps to connect/)
  assert.doesNotMatch(first, /Works only while/)
  const again = own({ kind: 'computer', scope: { workspace_id: 1 }, reconnect: true, onBack: noop, onConnected: noop })
  assert.match(text(again), /Works only while this app is open/)
  assert.match(text(again), /Bot User OAuth Token/)
  assert.match(again, /placeholder="xoxb-…"/)
  assert.match(again, /<button[^>]*disabled[^>]*>Save and connect|Save and connect<\/button>/)
})

// ── the trigger form's line and the Agents card ─────────────────────────────────────

test('the trigger line: uses the kind’s connection, or links to Integrations', () => {
  assert.match(text(uses({ kind: 'cloud', status: conn('cloud') })), /Uses Slack · Cloud connection \(always on\) Acme · Your own app · Listening/)
  assert.match(text(uses({ kind: 'computer', status: null })), /No Slack connection for this computer yet .*Connect Slack for this computer in Integrations/)
})

test('Agents › Connections is read-only: both kinds’ status and Manage in Integrations, no form', () => {
  globalThis.__slack = { shown: model.kindsFor('desktop', true).shown, statusOf: k => (k === 'cloud' ? conn('cloud', { via: 'varic' }) : null), error: '' }
  const html = card()
  const t = text(html)
  assert.match(t, /Manage in Integrations/)
  assert.match(t, /Cloud Acme · Varic’s app · serves Cloud agents Listening/)
  assert.match(t, /This computer Not connected Works only while this app is open on this computer\. Connect in Integrations/)
  assert.doesNotMatch(html, /<input/)
  assert.doesNotMatch(t, /Microsoft Teams|Save and connect|Allowed channels/)
  globalThis.__slack = { shown: model.kindsFor('web').shown, statusOf: () => conn('cloud', { listening: false, reason: 'Slack revoked Varic’s access.' }), error: '' }
  const web = text(card())
  assert.match(web, /Cloud agents use this connection\./)
  assert.doesNotMatch(web, /each use their own/)
  assert.match(web, /Not listening/)
  assert.doesNotMatch(web, /This computer/)
})

test('the trigger copy names the kind’s bot: @varic-local on this computer', async () => {
  const { readFileSync } = await import('node:fs')
  const src = ['TriggerCard.tsx', 'TriggerFields.tsx'].map(f => readFileSync(join(here, `../src/pages/DevToolsPage/AgentsLocalTab/Inspector/${f}`), 'utf8')).join('\n')
  for (const old of ['writes<Word>@varic', '>@varic</Word>', "'@varic can you"]) assert.ok(!src.includes(old), old)
  assert.match(src, /@\$\{bot\} can you look at this\?/)
  globalThis.__slack = { shown: model.kindsFor('desktop').shown, statusOf: () => null, error: '' }
  assert.match(text(card()), /Agents that run on this computer use this connection\./)
})

test('just saved, not yet heard: Connecting, calm — never a red Not listening with Reconnect', () => {
  const opening = conn('computer', { listening: false, connecting: true, reason: 'Connecting to Slack — this takes up to 30 seconds.' })
  assert.deepEqual(model.badge(opening), { label: 'Connecting…', tone: 'neutral' })
  assert.deepEqual(model.rowSummary([{ kind: 'computer', status: opening }]), { sentence: 'This computer · Connecting…', tone: 'muted', action: 'Manage' })
  const shown = text(section(sectionProps({ kind: 'computer', status: opening })))
  assert.match(shown, /Connecting to Slack/)
  assert.doesNotMatch(shown, /Not listening|Reconnect/)
})
