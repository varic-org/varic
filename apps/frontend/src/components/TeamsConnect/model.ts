// Microsoft Teams in one place: every word and every branch of the Teams dialog, its Integrations
// row, the Agents card and the trigger form's line, as data. A leaf (type imports only), so
// test/teams_connect.test.mjs runs it as it is. Teams is a Team-workspace connection only.
import type { TeamsConnection, TeamsRefusal } from '../../services/agentsTriggerTypes'
import type { Badge, Check, TriggerUse } from '../ChatConnect/model'

export const SUB = 'Mention Varic in a Teams channel to start an agent.'
export const FOR_LINE = 'For your team · always on · used by Team agents'
export const UNAVAILABLE = 'Teams needs a server it can reach — use a Cloud workspace.'
export const READ_BODY = 'Messages in channels and chats where Varic is added, the team and channel names, and the names of people who write to it. Nothing else in your Microsoft 365.'
export const WHO = 'Someone who can create app registrations in Microsoft Entra and add apps to Teams. If your organisation restricts either, Microsoft asks your admin.'
export const ADMIN_TOAST = 'Steps copied — paste them to your IT admin'
export const AZURE = 'https://portal.azure.com'
export const USED_BY = 'Your team’s agents use this connection.'
export const INTEGRATIONS_PATH = '/devtools?tab=integrations&section=teams'

// ── value checks, while pasting ───────────────────────────────────────────────────
const GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export function appIdCheck(raw: string, tenant: string): Check {
  const v = raw.trim()
  if (!v) return { tone: 'hint', text: 'Application (client) ID on Overview' }
  if (!GUID.test(v)) return { tone: 'bad', text: 'An App ID looks like 8-4-4-4-12 letters and digits' }
  if (v.toLowerCase() === tenant.trim().toLowerCase()) return { tone: 'bad', text: 'That’s the tenant ID — copy Application (client) ID' }
  return { tone: 'ok', text: 'Looks right' }
}
export function tenantCheck(raw: string, app: string): Check {
  const v = raw.trim()
  if (!v) return { tone: 'hint', text: 'Directory (tenant) ID on Overview' }
  if (!GUID.test(v)) return { tone: 'bad', text: 'A tenant ID looks like 8-4-4-4-12 letters and digits' }
  if (v.toLowerCase() === app.trim().toLowerCase()) return { tone: 'bad', text: 'That’s the App ID — copy Directory (tenant) ID' }
  return { tone: 'ok', text: 'Looks right' }
}
export function secretCheck(raw: string): Check {
  const v = raw.trim()
  if (!v) return { tone: 'hint', text: 'Certificates & secrets › New client secret › copy Value' }
  if (GUID.test(v)) return { tone: 'bad', text: 'That’s the Secret ID — copy the Value column instead' }
  return v.length >= 30 ? { tone: 'ok', text: 'Looks right' } : { tone: 'bad', text: 'That looks too short for a client secret' }
}
export const allOk = (app: string, tenant: string, secret: string) =>
  appIdCheck(app, tenant).tone === 'ok' && tenantCheck(tenant, app).tone === 'ok' && secretCheck(secret).tone === 'ok'
export function saveHint(app: string, tenant: string, secret: string): string {
  if (allOk(app, tenant, secret)) return ''
  return !app.trim() && !tenant.trim() && !secret.trim() ? 'Finish the steps to connect' : 'All three need to look right'
}

// ── errors: what, the one fix, and the field to go back to ─────────────────────────
export type Field = 'app_id' | 'tenant_id' | 'secret'
export function errorCopy(r: TeamsRefusal): { what: string; fix: string; field?: Field } {
  switch (r.code) {
    case 'secret': return { what: 'Microsoft didn’t accept the client secret.', field: 'secret',
      fix: 'Copy the secret’s Value, not its Secret ID. It’s shown only once, so make a new one if you can’t see it.' }
    case 'app_id': return { what: 'Microsoft doesn’t know this App ID in that tenant.', field: 'app_id',
      fix: 'Copy Application (client) ID and Directory (tenant) ID again from the app registration’s Overview.' }
    case 'tenant_id': return { what: 'Microsoft didn’t take this Tenant ID.', field: 'tenant_id',
      fix: 'Copy Directory (tenant) ID again from the app registration’s Overview. Varic needs a Single Tenant bot.' }
    case 'taken': return { what: r.detail, fix: 'A bot and its tenant serve one Varic workspace. Disconnect it there, or create a new bot.' }
    case 'other_tenant': return { what: 'This workspace is connected to another Microsoft tenant.', fix: 'Disconnect Teams first: a workspace holds one tenant.' }
    case 'workspace': return { what: UNAVAILABLE, fix: 'Set up Teams in a Cloud workspace.' }
    default: return { what: 'Teams didn’t connect.', fix: 'Check the three values and try again.' }
  }
}

// ── status: badge, row sentence, read-only line ─────────────────────────────────────
export function badge(s: TeamsConnection | null): Badge {
  if (!s?.connected) return { label: 'Not connected', tone: 'neutral' }
  if (s.listening) return { label: 'Listening', tone: 'success' }
  return s.waiting ? { label: 'Waiting for Teams', tone: 'neutral' } : { label: 'Not listening', tone: 'danger' }
}
const teamNames = (s: TeamsConnection) => s.teams.map(t => t.name).join(', ')
/** The Integrations row for Teams: one sentence and the one action, or none where Teams can't be. */
export function rowSummary(s: TeamsConnection | null):
  { sentence: string; tone: 'muted' | 'ok' | 'bad'; action: 'Connect Teams' | 'Fix' | 'Manage' | null } {
  if (s && !s.available) return { sentence: UNAVAILABLE, tone: 'muted', action: null }
  if (!s?.connected) return { sentence: 'Not connected', tone: 'muted', action: 'Connect Teams' }
  if (s.waiting) return { sentence: 'Team · Waiting for Teams', tone: 'muted', action: 'Manage' }
  if (!s.listening) return { sentence: `Team · Not listening — ${s.reason}`, tone: 'bad', action: 'Fix' }
  return { sentence: ['Team', teamNames(s), 'Listening'].filter(Boolean).join(' · '), tone: 'ok', action: 'Manage' }
}
export function readOnlyLine(s: TeamsConnection | null): string {
  if (s && !s.available) return UNAVAILABLE
  if (!s?.connected) return 'Not connected'
  return [teamNames(s), 'Your own bot', 'serves Team agents'].filter(Boolean).join(' · ')
}
export function facts(s: TeamsConnection): [string, string][] {
  return [['Microsoft tenant', s.tenant_id], ['Bot', 'Your own bot'], ['Lives', 'On the Varic server · always on'],
    ['Serves', 'Team agents'], ['In teams', teamNames(s)]]
}

/** Not listening: what is wrong, the one fix, and its button. The tenant blocking channel read
 *  is fixed by the Teams admin, so its button copies a note for them. */
export const BLOCKED_CODE = 'channel_access_blocked'
export function notListening(s: TeamsConnection): { what: string; fix: string; action: 'Copy admin note' | 'Reconnect' } {
  if (s.code === BLOCKED_CODE) return { what: `Not listening — ${s.reason}`, action: 'Copy admin note',
    fix: 'Ask your Teams admin to allow apps to read the channels they’re added to, then add Varic to the team again.' }
  return { what: `Not listening — ${s.reason}`, fix: 'Your team’s agents can’t hear Teams until you reconnect.', action: 'Reconnect' }
}
export const ADMIN_NOTE_TOAST = 'Note copied — paste it to your Teams admin'
export function adminNote(bot: string): string {
  return `Please let our Teams app "${bot}" read the channels it is added to.

${bot} is our team's AI assistant. When it is added to a team, Teams asks for resource-specific consent (RSC): read that team's channel messages, channel names and members, and the messages of chats it is added to. Nothing else in Microsoft 365. Our tenant blocks this today, so ${bot} can't hear its channels.

1. Teams admin centre → Teams apps → Manage apps → Actions → Org-wide app settings → Resource-specific consent: let team owners give consent to apps (or allow it for ${bot}).
2. A team owner then removes ${bot} from the team and adds it again, which grants the access.`
}
/** What a successful save says, from the status the server answered. */
export const savedToast = (s: TeamsConnection) => `Teams connected · Team · ${badge(s).label}`

// ── the trigger form ─────────────────────────────────────────────────────────────────
/** A Teams channel id (a team's id is its General channel's). */
export const isTeamsChannel = (id: string | undefined) => !!id?.startsWith('19:')
/** A Teams channel as the picker and labels say it: "Engineering › General". */
export const channelLabel = (team: string, channel: string) => `${team} › ${channel}`
/** Every channel of every team the bot is in; a team Teams didn't list yet offers its General. */
export function teamsChannels(s: TeamsConnection | null): { id: string; label: string; team: string }[] {
  return (s?.teams ?? []).flatMap(t => (t.channels ?? [{ id: t.id, name: 'General' }])
    .map(c => ({ id: c.id, label: channelLabel(t.name, c.name), team: t.name })))
}
export function triggerUse(s: TeamsConnection | null): TriggerUse {
  if (!s?.connected) return { tone: 'warn', title: 'No Teams connection for your team yet', sub: 'Team agents use the Team connection.',
    link: 'Connect Teams for your team in Integrations' }
  if (!s.listening) return { tone: 'bad', title: 'Uses Teams · Team connection — not listening', sub: s.reason, link: 'Fix in Integrations' }
  return { tone: 'ok', title: 'Uses Teams · Team connection (always on)', sub: [teamNames(s), 'Your own bot', 'Listening'].filter(Boolean).join(' · ') }
}

// ── "Send these steps to your IT admin" ─────────────────────────────────────────────
export function adminSteps(endpoint: string): string {
  return `Setting up Microsoft Teams for Varic (Team connection) — about 5 minutes.
You need to be able to create app registrations in Microsoft Entra and add apps to Teams.

1. portal.azure.com → Create a resource → Azure Bot → Create.
   Type of App: Single Tenant · Create new Microsoft App ID · free F0 tier is fine.
2. In the bot: Configuration → Messaging endpoint → paste: ${endpoint} → Apply.
3. Channels → Microsoft Teams → Apply.
4. Configuration → Manage Password → Certificates & secrets → New client secret → copy its Value.
   From Overview, copy Application (client) ID and Directory (tenant) ID.
5. Paste the three into Varic: Integrations › Microsoft Teams › Set up your Teams bot.
   Don’t send the secret in chat — use a password manager if someone else pastes it.
6. Varic then offers "Download Teams app". Upload it in Teams admin centre → Teams apps → Manage apps → Upload new app, and allow it.`
}
