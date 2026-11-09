// How a project pays for Claude: the state of each option, and every word the three
// surfaces (create modal, Integrations, checklist) say about it.
//
// A REACT-FREE LEAF with type-only imports, so `node --test` runs the real thing and the
// surfaces cannot drift: they all read their sentences from here.
//
// Run: npm test -w apps/frontend  (test/claude_access.test.mjs)
import type { Connection } from '../../services/connectionTypes'
import type { CredentialStatus } from '../../services/devtoolsService'

export type Access = 'subscription' | 'api_key'
export const ACCESSES: Access[] = ['subscription', 'api_key']
export type OptionState =
  | 'unset' | 'connecting' | 'saving' | 'saved' | 'working' | 'refused'
  | 'checking' | 'valid' | 'invalid' | 'unchecked'

/**
 * Which option the project spends, or null when the status does not say (not loaded, or a
 * server that predates the choice): null means "draw what shipped before".
 */
export function accessInUse(
  status: Pick<CredentialStatus, 'model_access'> | null | undefined,
): Access | null {
  if (!status?.model_access) return null
  return status.model_access === 'subscription' ? 'subscription' : 'api_key'
}

/** The served state, never re-derived: `row.state` is the classifier's answer about the API
 *  key. The token has its own answer — what the last run said about it
 *  (`subscription_validated_at` / `subscription_error`) — which a key saved beside it never
 *  rewrites, so a token that worked still reads Working after a switch away and back. A
 *  backend that does not serve those two falls back to the record: its stamps describe the
 *  key whenever one is saved, so there a token beside a key is only ever `saved`. */
export function optionState(
  opt: Access, status: CredentialStatus, row: Pick<Connection, 'state'> | null,
): OptionState {
  if (opt === 'api_key') {
    if (!status.anthropic_set) return 'unset'
    if (row?.state === 'valid' || row?.state === 'invalid') return row.state
    return 'unchecked'
  }
  if (!status.subscription_set) return 'unset'
  if (status.subscription_validated_at !== undefined) {
    if (status.subscription_validated_at) return 'working'
    return status.subscription_error ? 'refused' : 'saved'
  }
  if (status.anthropic_set) return 'saved'
  if (row?.state === 'valid') return 'working'
  return row?.state === 'invalid' ? 'refused' : 'saved'
}

/** When an option was last seen working: the token's own stamp where the backend serves
 *  one, else the record's (which is the key's). */
export function checkedAt(opt: Access, status: CredentialStatus, recordStamp: string | null): string | null {
  if (opt === 'subscription' && status.subscription_validated_at !== undefined) return status.subscription_validated_at
  return recordStamp
}

/** Why the subscription cannot be chosen here, or null when it can. Absent fields (a
 *  backend older than the capability) say nothing up front; a 409 still does. */
export function subscriptionUnavailable(
  s: Pick<CredentialStatus, 'subscription_available' | 'subscription_unavailable_reason'> | null | undefined,
): string | null {
  if (!s || s.subscription_available !== false) return null
  return s.subscription_unavailable_reason || COPY.unavailableFallback
}

export const COPY = {
  group: 'Pay for Claude with',
  title: { subscription: 'Claude subscription', api_key: 'Anthropic API key' } as Record<Access, string>,
  short: { subscription: 'Claude subscription', api_key: 'API key' } as Record<Access, string>,
  cost: {
    subscription: 'Uses your Pro or Max plan. No charge per ticket.',
    api_key: 'Billed per use by Anthropic. Tickets show real cost.',
  } as Record<Access, string>,
  closeLabel: 'Close Claude settings',
  // The desktop app: its backend keeps them, in its own store on this computer, and a key
  // does reach its vendor.
  storedHere: 'Credentials are stored by Varic on this computer and used only by your runs.',
  sealedCloud: 'Encrypted at rest and used only by your runs.',
  createHelper: 'You can change this any time in Settings → AI providers.',
  createDescription: 'The AI that builds this project, and how it connects.',
  inUse: 'In use · ',
  notInUse: 'Saved, not in use',
  connect: 'Connect Claude',
  reconnect: 'Reconnect',
  pasteInstead: 'Paste a token instead',
  connectingHint: 'Finish signing in in your browser. This stays open 5 minutes.',
  tokenPlaceholder: 'sk-ant-oat01-…',
  tokenToggle: 'subscription token',
  saveToken: 'Save token',
  keyInstruction: 'Paste your Anthropic API key.',
  getKey: 'Get a key →',
  keyPlaceholder: 'sk-ant-api03-…',
  keyToggle: 'API key',
  saveKey: 'Save key',
  saveAndCheck: 'Save and check',
  cancel: 'Cancel',
  willSwitch: {
    subscription: 'This project switches to your subscription once it is connected.',
    api_key: 'This project switches to the API key once it passes the check.',
  } as Record<Access, string>,
  keyNotSwitched: 'Saved, but not in use — the check did not pass.',
  misplaced: {
    api_key: 'That’s an Anthropic API key, not a subscription token.',
    subscription: 'That’s a Claude subscription token, not an API key.',
  } as Record<Access, string>,
  useMisplaced: {
    api_key: 'Use it as the API key', subscription: 'Use my subscription instead',
  } as Record<Access, string>,
  wrongShapeToken: 'That doesn’t look like a subscription token — it should start with sk-ant-oat01.',
  wrongShapeKey: 'That doesn’t look like an Anthropic API key — it should start with sk-ant-.',
  saveFailed: {
    subscription: 'Couldn’t save the token — try again.',
    api_key: 'Couldn’t save the key — try again.',
  } as Record<Access, string>,
  checkFailed: 'Couldn’t ask Anthropic just now — try again.',
  unavailableFallback: 'This project can’t use a Claude subscription.',
  cloudKeyOnly: 'A cloud project can only use an API key.',
  onSubscription: 'This project is set to a Claude subscription.',
  addKeyToSwitch: 'Add an API key to switch.',
  menuLabel: (opt: Access) => `More options for ${COPY.title[opt]}`,
  replace: { subscription: 'Replace token…', api_key: 'Replace key…' } as Record<Access, string>,
  checkNow: 'Check now',
  checkAgain: 'Check again',
  keyUnreached: 'Saved, but Anthropic could not be reached to check it',
  remove: 'Remove',
  removed: { subscription: 'Subscription token removed.', api_key: 'API key removed.' } as Record<Access, string>,
  removeFailed: 'Couldn’t remove it — try again.',
  switchTo: {
    subscription: 'Switch to Claude subscription', api_key: 'Switch to API key',
  } as Record<Access, string>,
  switchNote: {
    api_key: 'Tickets already running finish on your subscription. New ones use the API key.',
    subscription: 'Tickets already running finish on the API key. New ones use your subscription.',
  } as Record<Access, string>,
  switchFailed: 'Couldn’t switch — try again.',
  loadFailed: 'Couldn’t load how this project pays for Claude.',
  tryAgain: 'Try again',
  manage: 'Manage',
  manageMenu: 'Manage…',
  fix: 'Fix',
  chip: 'Claude',
  costTooltip: 'Covered by your Claude subscription. This is what the same work would cost '
    + 'on an API key — you were not charged it.',
}

export function removeConfirm(opt: Access, inUse: boolean): string {
  if (opt === 'subscription') {
    return inUse
      ? 'Remove the subscription token? This project is using it — tickets will not run until you connect again or switch to an API key.'
      : 'Remove the subscription token? You would have to connect again to use it.'
  }
  return inUse
    ? 'Remove the API key? This project is using it — tickets will not run until you add a key or switch to your subscription.'
    : 'Remove the API key? You would have to paste it again to use it.'
}

export interface LineInput {
  /** The vendor's own words for a rejected key. */
  error?: string
  /** "2m ago" — computed by the caller (`timeAgo`), so this file imports nothing at runtime. */
  ago?: string
  /** This screen just asked Anthropic about the key (a save, or a check) and the record
   *  still says not checked: the request did not get there. */
  asked?: boolean
}

/** What a state says, without the in-use prefix. */
export function stateWords(state: OptionState, { error = '', ago = '', asked = false }: LineInput = {}): string {
  switch (state) {
    case 'unset': return 'Not connected'
    case 'connecting': return 'Connecting…'
    case 'saving': return 'Saving…'
    case 'checking': return 'Checking…'
    case 'saved': return 'Saved — checked on the first run'
    case 'working':
    case 'valid': return ago ? `Working — checked ${ago}` : 'Working'
    case 'refused': return 'Claude did not accept this token on the last run'
    case 'invalid': return `Rejected — ${error || 'Anthropic refused it'}`
    // No answer from Anthropic is recorded: nobody has asked yet, or a check could not
    // reach it (the server records no rejection for that). Only a screen that just asked
    // knows which, so only it says the second.
    case 'unchecked': return asked ? COPY.keyUnreached : 'Saved — not checked yet'
  }
}

/** A semantic token. Only the option being SPENT is ever coloured: a broken credential
 *  nothing uses is not an alarm. */
export function stateColor(state: OptionState, inUse: boolean): string {
  if (!inUse) return 'fg.muted'
  if (state === 'working' || state === 'valid') return 'success.solid'
  if (state === 'refused' || state === 'invalid') return 'danger.solid'
  return state === 'unchecked' ? 'warning.solid' : 'fg.muted'
}

export interface ClaudeSlotView {
  inUse: Access
  state: OptionState
  /** Which endpoint can ask Anthropic about the option being spent. Only a key can be asked. */
  door: 'connection' | 'project' | 'none'
  /** The status the view was made from, for `checkedAt`. */
  status: CredentialStatus
}

/** The Integrations row for Claude, or null where the row keeps its old shape. */
export function claudeSlot(
  status: CredentialStatus | null,
  row: Pick<Connection, 'state' | 'can_check'> | null,
): ClaudeSlotView | null {
  const inUse = accessInUse(status)
  if (!inUse || !status) return null
  const state = optionState(inUse, status, row)
  const door = inUse !== 'api_key' || state === 'unset' ? 'none' : row?.can_check ? 'connection' : 'project'
  return { inUse, state, door, status }
}

/** The Integrations row's second line: the choice, then its state. */
export function rowSentence(inUse: Access, state: OptionState, input: LineInput = {}): string {
  return `${COPY.short[inUse]} · ${stateWords(state, input)}`
}

/** The row's state in the list's own vocabulary, so tinting and the one solid button
 *  follow the option being spent and nothing else. */
export function rowState(state: OptionState): 'unset' | 'stored' | 'valid' | 'invalid' | 'unchecked' | 'checking' {
  switch (state) {
    case 'unset': return 'unset'
    case 'working':
    case 'valid': return 'valid'
    case 'refused':
    case 'invalid': return 'invalid'
    case 'unchecked': return 'unchecked'
    case 'saved': return 'stored'
    default: return 'checking'
  }
}

export function rowButton(state: OptionState): string {
  if (state === 'unset') return COPY.connect
  return state === 'refused' || state === 'invalid' ? COPY.fix : COPY.manage
}

/** The workstream header chip: it follows the option being spent. `row` is only needed to
 *  hear that a run refused the subscription token; without it a stored token reads as fine. */
export function chipView(
  inUse: Access, status: CredentialStatus, row: Pick<Connection, 'state'> | null,
): { ok: boolean; title: string } {
  const ok = inUse === 'subscription'
    ? optionState('subscription', status, row) !== 'unset' && optionState('subscription', status, row) !== 'refused'
    : status.anthropic_valid
  if (!ok) return { ok, title: 'Claude needs attention' }
  return { ok, title: inUse === 'subscription' ? 'Claude subscription connected' : 'Claude API key working' }
}

/** The options the workspace already holds, off its AI keys (names only). */
export function workspaceAccesses(keys: { keys: { provider: string }[] } | null | undefined): Access[] {
  const names = new Set((keys?.keys ?? []).map(k => k.provider))
  return ACCESSES.filter(a => names.has(a === 'subscription' ? 'subscription' : 'anthropic'))
}

/** The option a create starts on: a key in the cloud; on this computer what the workspace holds,
 *  its subscription first, else the subscription. */
export function createDefault(isCloud: boolean, held: Access[]): Access {
  if (isCloud) return 'api_key'
  return held.includes('subscription') || !held.includes('api_key') ? 'subscription' : 'api_key'
}

export type CostBasis = 'plan' | 'spend'

/** Whether a ticket's dollar figure is money charged (`spend`) or plan usage. */
export function costBasis(modelAccess: string | undefined): CostBasis {
  return modelAccess === 'subscription' ? 'plan' : 'spend'
}

/** The ticket card's cost figure. On a subscription a zero is dropped: `$0.0000` reads as
 *  "free forever" or "broken". */
export function costLabel(basis: CostBasis, usd: number): string {
  const figure = `$${usd.toFixed(4)}`
  if (basis === 'spend') return figure
  return usd === 0 ? 'plan usage' : `≈ ${figure} plan usage`
}
