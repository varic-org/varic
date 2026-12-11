// Slack in one place: every word and every branch of the Slack dialog, the Agents card and the
// trigger form's line, as data. A leaf (type imports only), so test/slack_connect.test.mjs runs
// it as it is.
import type { SlackConnection, SlackKind, SlackRefusal } from '../../services/agentsTriggerTypes'

export const KINDS: Record<SlackKind, {
  name: string; forLine: string; lives: string; serves: string; handle: string
  /** The button that starts your own app's setup, as the dialog draws it. */
  ownButton: string
  /** The Agents card's line when this is the only kind shown. */
  usedBy: string
}> = {
  cloud: { name: 'Cloud', forLine: 'For your team · always on · used by Cloud agents',
    lives: 'On cloud Varic · always on', serves: 'Cloud agents', handle: 'varic',
    ownButton: 'Use your own Slack app', usedBy: 'Cloud agents use this connection.' },
  computer: { name: 'This computer', forLine: 'Only you · used by This computer agents',
    lives: 'In the Varic app on this computer', serves: 'This computer agents', handle: 'varic-local',
    ownButton: 'Set up your own Slack app', usedBy: 'Agents that run on this computer use this connection.' },
}
export const OPEN_NOTE = 'Works only while this app is open on this computer.'
export const WEB_NOTE = 'Slack for just your computer is set up in the Varic desktop app.'
export const UPDATE_NOTE = 'Update the Varic app to set up Slack for just this computer.'
export const SUB = 'Mention the Varic bot in Slack to start an agent.'
export const SLACK_APPS = 'https://api.slack.com/apps'

/** Where the page is drawn decides which kinds it manages. A server's page (the web, or the
 *  desktop's view of the server) manages Cloud; the desktop app's own page, This computer. The
 *  other kind, where the app has one, is shown with a door to the page that manages it. */
export type Place = 'web' | 'cloudWindow' | 'desktop'
export type Shown = { kind: SlackKind; manage: boolean }
/** `handsBack`: the desktop shell opens This computer's page from its hosted view (an older
 *  shell does not, and its hosted page then offers no door it would not open). */
export function kindsFor(place: Place, signedIn = false, handsBack = true): { shown: Shown[]; note: string } {
  const cloud: Shown = { kind: 'cloud', manage: place !== 'desktop' }
  if (place === 'web') return { shown: [cloud], note: WEB_NOTE }
  if (place === 'cloudWindow') return handsBack
    ? { shown: [cloud, { kind: 'computer', manage: false }], note: '' } : { shown: [cloud], note: UPDATE_NOTE }
  return { shown: [...(signedIn ? [cloud] : []), { kind: 'computer', manage: true }], note: '' }
}

// ── token checks, while pasting ───────────────────────────────────────────────────
export type Check = { tone: 'hint' | 'ok' | 'bad'; text: string }
export function botCheck(raw: string): Check {
  const v = raw.trim()
  if (!v) return { tone: 'hint', text: 'Starts with xoxb-' }
  if (v.startsWith('xoxb-')) return { tone: 'ok', text: 'Looks right' }
  if (v.startsWith('xoxp-')) return { tone: 'bad', text: 'That’s a user token — copy the Bot User OAuth Token instead' }
  if (v.startsWith('xapp-')) return { tone: 'bad', text: 'That’s the app-level token — it goes in step 4' }
  return { tone: 'bad', text: 'A bot token starts with xoxb-' }
}
export function appCheck(raw: string): Check {
  const v = raw.trim()
  if (!v) return { tone: 'hint', text: 'Starts with xapp-' }
  if (v.startsWith('xapp-')) return { tone: 'ok', text: 'Looks right' }
  if (v.startsWith('xoxb-')) return { tone: 'bad', text: 'That’s the bot token — it goes in step 3' }
  if (v.startsWith('xoxp-')) return { tone: 'bad', text: 'That’s a user token — generate an app-level token (xapp-)' }
  return { tone: 'bad', text: 'An app-level token starts with xapp-' }
}
export function saveHint(bot: string, app: string): string {
  if (botCheck(bot).tone === 'ok' && appCheck(app).tone === 'ok') return ''
  return !bot.trim() && !app.trim() ? 'Finish the steps to connect' : 'Both tokens need to look right'
}

// ── errors: what, the one fix, which step ─────────────────────────────────────────
export type ErrorCase = 'rejected' | 'appscope' | 'scopes' | 'taken' | 'apptaken' | 'other'
export function errorCase(code: SlackRefusal['code'] | undefined): ErrorCase {
  return code === 'bot_token' ? 'rejected' : code === 'app_token' ? 'appscope' : code === 'scopes' ? 'scopes'
    : code === 'taken' ? 'taken' : code === 'app_taken' ? 'apptaken' : 'other'
}
export function errorCopy(c: ErrorCase, team = 'This Slack workspace'): { what: string; fix: string; step?: 3 | 4 } {
  switch (c) {
    case 'rejected': return { what: 'Slack didn’t accept the bot token.', step: 3,
      fix: 'Copy the Bot User OAuth Token again from Install App — it changes each time you reinstall — and paste it in step 3.' }
    case 'appscope': return { what: 'This app-level token can’t open a connection.', step: 4,
      fix: 'In Basic Information › App-Level Tokens, generate a new token with connections:write, then paste it in step 4.' }
    case 'scopes': return { what: 'Your Slack app is missing permissions Varic needs.',
      fix: 'Copy updated manifest, paste it in your app’s App Manifest page and Save, then Reinstall to Workspace.' }
    case 'taken': return { what: `${team} is already connected to another Varic workspace.`,
      fix: 'A Slack workspace connects to one Varic workspace. Disconnect it there first, or pick a different Slack workspace.' }
    case 'apptaken': return { what: 'This Slack app is already connected elsewhere in Varic.',
      fix: 'One Slack app can serve one connection. Create a separate app from the manifest in step 1, then paste its tokens.' }
    default: return { what: 'Slack didn’t connect.', fix: 'Check both tokens and try again.' }
  }
}
export function forcedHelp(c: ErrorCase | null, field: 'bot' | 'app'): string {
  if (c === 'rejected' && field === 'bot') return 'Slack didn’t accept the last one — paste it again'
  if (c === 'appscope' && field === 'app') return 'Needs connections:write — generate a new one'
  return ''
}

// ── status: badge, row sentence, read-only rows ─────────────────────────────────────
export type Badge = { label: string; tone: 'neutral' | 'success' | 'danger' }
export function badge(s: SlackConnection | null): Badge {
  if (!s?.connected) return { label: 'Not connected', tone: 'neutral' }
  if (s.listening) return { label: 'Listening', tone: 'success' }
  return s.connecting ? { label: 'Connecting…', tone: 'neutral' } : { label: 'Not listening', tone: 'danger' }
}
export function appLabel(s: SlackConnection): string {
  return s.via === 'varic' ? 'Varic’s app' : s.via === 'bot_only' ? 'A bot token only' : 'Your own app'
}
export function handle(s: SlackConnection | null, kind: SlackKind): string {
  return s?.connected && s.bot_user ? s.bot_user : KINDS[kind].handle
}
/** The Integrations row for Slack: one sentence and the one action. */
export function rowSummary(shown: { kind: SlackKind; status: SlackConnection | null }[]):
  { sentence: string; tone: 'muted' | 'ok' | 'bad'; action: 'Connect Slack' | 'Fix' | 'Manage' } {
  const on = shown.filter(x => x.status?.connected)
  if (!on.length) return { sentence: 'Not connected', tone: 'muted', action: 'Connect Slack' }
  const opening = on.find(x => !x.status!.listening && x.status!.connecting)
  if (opening) return { sentence: `${KINDS[opening.kind].name} · Connecting…`, tone: 'muted', action: 'Manage' }
  const broken = on.find(x => !x.status!.listening)
  if (broken) return { sentence: `${KINDS[broken.kind].name} · Not listening — ${broken.status!.reason}`, tone: 'bad', action: 'Fix' }
  const team = on[0].status!.team
  return { sentence: `${on.map(x => KINDS[x.kind].name).join(' and ')}${team ? ` · ${team}` : ''} · Listening`, tone: 'ok', action: 'Manage' }
}
export function readOnlyLine(kind: SlackKind, s: SlackConnection | null): string {
  if (!s?.connected) return 'Not connected'
  return [s.team, appLabel(s), `serves ${KINDS[kind].serves}`].filter(Boolean).join(' · ')
}

// ── the trigger form: which connection a Slack trigger uses ───────────────────────────
export type TriggerUse = { tone: 'ok' | 'warn' | 'bad'; title: string; sub: string; link?: string }
export function triggerUse(kind: SlackKind, s: SlackConnection | null): TriggerUse {
  if (!s?.connected) return {
    tone: 'warn',
    title: `No Slack connection for ${kind === 'computer' ? 'this computer' : 'the cloud'} yet`,
    sub: kind === 'computer' ? 'This agent runs on this computer, so it needs the This computer connection.' : 'Cloud agents use the Cloud connection.',
    link: kind === 'computer' ? 'Connect Slack for this computer in Integrations' : 'Connect Slack for the cloud in Integrations',
  }
  if (!s.listening) return { tone: 'bad', title: `Uses Slack · ${KINDS[kind].name} connection — not listening`, sub: s.reason, link: 'Fix in Integrations' }
  return {
    tone: 'ok',
    title: kind === 'cloud' ? 'Uses Slack · Cloud connection (always on)' : 'Uses Slack · This computer connection — works while this app is open',
    sub: [s.team, appLabel(s), 'Listening'].filter(Boolean).join(' · '),
  }
}
/** The Integrations deep link that opens Slack with `kind` showing. */
export function integrationsPath(kind: SlackKind): string {
  return `/devtools?tab=integrations&section=${kind === 'computer' ? 'slack-computer' : 'slack'}`
}

// ── "Send these steps to your Slack admin" ──────────────────────────────────────────
export function adminSteps(kind: SlackKind, manifest: string): string {
  const k = KINDS[kind]
  return `Setting up Slack for Varic (${k.name} connection) — about 3 minutes.
You need permission to create apps in our Slack workspace.

1. Open ${SLACK_APPS} → Create New App → Paste a manifest.
2. Pick our workspace, paste the manifest below, then Next → Create.
3. Install App → Install to Workspace → Allow. (If new apps need approval, Slack sends the request to a Slack admin.)
4. On Install App, copy the Bot User OAuth Token (starts with xoxb-).
5. Basic Information → App-Level Tokens → Generate Token and Scopes → add connections:write → Generate. Copy it (starts with xapp-).
6. Paste both into Varic: Integrations › Slack › ${k.name} › ${k.ownButton}. Don’t send tokens in chat — use a password manager if someone else pastes them.

Manifest:
${manifest}`
}
