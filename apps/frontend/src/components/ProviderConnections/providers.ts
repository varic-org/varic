// The credential shape rules and the status copy — the leaf this family shares. The providers
// themselves (names, colours, key shapes) are the registry's (`src/providers/registry.ts`).
//
// The unions and ConnRow moved to `src/types/providers.ts`: hooks/ and ProjectsPage/
// speak them too, and a shared vocabulary defined inside one of the trees sharing it
// makes the others import inward.
import type { ConnKind, ConnRow, ConnStatus } from '../../types/providers'
import { OAUTH_TOKEN_RE, keyRejection, providerDot, providerLabel, providerMethod } from '../../providers/registry'

/** A credential row's provider takes a subscription token on this computer (Claude's plan);
 *  every other row takes an API key on both planes. */
const takesToken = (kind: ConnKind) => !!providerMethod(kind, 'subscription')

/** Is this value usable AS THIS PLANE'S credential? Cloud bills an API key; desktop signs
 *  in for a subscription — except the key-only vendors, which paste a key on both.
 *
 *  ONE definition, because it used to be two. The paste lane refused a bad shape here, and
 *  the create wizard re-derived its own rule to decide what to put in the request body. A
 *  row could satisfy the first and not the second, and then nothing said so. */
export function credShapeOk(kind: ConnKind, value: string, isCloudFlow: boolean): boolean {
  if (!value) return false
  return isCloudFlow || !takesToken(kind) ? keyRejection(kind, value) === null : OAUTH_TOKEN_RE.test(value)
}

/** Why this value cannot act on this plane, in the user's words, or null when it can. */
export function credRejection(kind: ConnKind, value: string, isCloudFlow: boolean): string | null {
  if (credShapeOk(kind, value, isCloudFlow)) return null
  if (isCloudFlow || !takesToken(kind)) return keyRejection(kind, value)
  return 'That doesn’t look like a subscription token — it should start with sk-ant-oat01.'
}

/** THE credential this row hands Create in the request body, or '' when it hands none.
 *
 *  Keyed on the VALUE, never on the status alone. The wizard asked two different questions:
 *  `willDeliver` — which drew the "added but not set up" warning and the harness picker's
 *  connected vendors — accepted a STATUS, while the submit payload accepted only `token` or
 *  a `paste` passing its own regex. So a row could read as set up on screen and put nothing
 *  in the request. The project was then created with no credential and no warning, and the
 *  first thing the user saw was "Stopped — needs credentials" in a console that has no
 *  control to fix it. Both callers answer from here now. */
export function payloadCredential(row: ConnRow | undefined, isCloudFlow: boolean): string {
  if (!row) return ''
  // `connecting`/`saving` are mid-flight; `staged`/`connected`/`failed` hold nothing that
  // travels in the body. Only a pasted value does.
  if (row.status !== 'token' && row.status !== 'paste') return ''
  const value = (row.token ?? '').trim()
  return credShapeOk(row.kind, value, isCloudFlow) ? value : ''
}

/** Will the project ACTUALLY receive this row's credential?
 *
 *  Either the request body carries it, or MAIN has one parked from a browser sign-in and
 *  seals it onto the new project id after Create. That second case is desktop-only by
 *  construction: a sign-in yields a SUBSCRIPTION token, and cloud runs execute on our box
 *  and bill an API key — so on cloud a `connected` row promises something the project could
 *  never use, and saying "connected" about it is the lie this function refuses to tell. */
export function rowDelivers(row: ConnRow, isCloudFlow: boolean): boolean {
  if (row.status === 'connected') return !isCloudFlow
  // A paste lane opened from a settled row: MAIN still holds what the sign-in parked, so
  // cancelling out leaves the project supplied. Only `connected` parks anything there — a
  // previous `token` lives on the row and is answered by its value, like any other.
  if (row.status === 'paste' && row.prev === 'connected') return !isCloudFlow
  return payloadCredential(row, isCloudFlow) !== ''
}

/** How a credential row draws its provider: the registry's name and colour, and whether a token
 *  may be pasted (Claude's plan) or only a key (`keyOnly`). */
function rowProvider(kind: ConnKind) {
  return { name: providerLabel(kind), dot: providerDot(kind), canPaste: takesToken(kind), keyOnly: !takesToken(kind) }
}

const KEY_STATUS_TEXT: Partial<Record<ConnStatus, string>> = {
  staged: 'No key yet',
  paste: 'Paste a key',
  saving: 'Saving…',
  token: 'Key added — saved on create',
}

/** What a pasted key's row says per provider, where it differs: only an Anthropic key is
 *  asked about when the project is created. An OpenAI or Gemini key is stored and first
 *  used by a run, so "validated" was a check nobody makes. */
const KEY_ADDED_TEXT: Partial<Record<ConnKind, string>> = {
  anthropic: 'Key added — validated on create',
}

const STATUS_TEXT: Record<ConnStatus, string> = {
  staged: 'Not connected',
  connecting: 'Connecting…',
  paste: 'Paste a token',
  saving: 'Saving…',
  connected: 'Connected — sealed on create',
  // Nothing round-trips a pasted token, so claiming "Connected" would be a guess.
  token: 'Token added — checked on the first run',
  failed: 'Didn’t connect',
}

const RAIL: Partial<Record<ConnStatus, string>> = {
  staged: 'accent.solid',
  connecting: 'accent.solid',
  paste: 'accent.solid',
  saving: 'accent.solid',
  failed: 'danger.solid',
}

/** The create wizard's copy PROMISES a later Create ("sealed on create"). On a project
 *  that already exists the credential lands now, so the same words would be a lie. */
const SETTLED_NOW: Partial<Record<ConnStatus, string>> = {
  connected: 'Connected',
  token: 'Saved — checked on the first run',
}

export { rowProvider, KEY_ADDED_TEXT, KEY_STATUS_TEXT, STATUS_TEXT, RAIL, SETTLED_NOW }
