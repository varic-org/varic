// What a ticket whose work was not delivered says, and which action leads — decided here,
// PURE (no react, no service layer), so `test/delivery_failure.test.mjs` runs it under
// node's built-in runner (the namingState.ts arrangement). The card, the side panel and
// the editor render what this module decides and add nothing.
//
// The kind comes from the server (the runner classified git's output). Nothing here reads
// GitHub's text for meaning: it is shown, never sniffed.

import type { DeliveryFailureKind, TicketRow } from '../../../services/devtoolsService/ticketTypes'

export type DeliveryAction = 'rename' | 'retry' | 'reconnect' | 'naming'

/** What the board threads to every card about its Workstream's delivery. */
export interface DeliveryContext {
  /** A sync or ship is running. */
  busy: boolean
  /** A delivery (retry or rename) is with the runner. */
  delivering: boolean
  ownBranch: string
  userOwned: boolean
  onRetry: (ticketId: string) => void
  onRename: (ticketId: string) => void
}

export interface FailureFace {
  /** The cause line. `name`, when set, goes between `lead` and `tail` in mono. */
  lead: string
  name?: string
  tail?: string
  /** Show GitHub's words (the kinds where GitHub said something worth reading). */
  showsText: boolean
  /** Empty while a rename is pushing: there is nothing to press. */
  primary: DeliveryAction | null
  secondary: DeliveryAction | null
  /** The primary is the accent button. Legacy jobs keep today's quieter look. */
  primarySolid: boolean
  pushing: boolean
}

const CAUSE: Record<Exclude<DeliveryFailureKind, '' | 'other' | 'name_taken'>, string> = {
  branch_refused: 'GitHub refused the branch name.',
  commit_refused: 'GitHub refused a commit message.',
  push_refused: 'GitHub refused the push.',
  auth: 'GitHub didn’t accept Varic’s sign-in for this repository.',
  network: 'Varic couldn’t reach GitHub.',
  pull_request: 'The branch was pushed, but the pull request didn’t open.',
}

export const BUSY_TIP = 'Wait for the current sync or ship to finish.'
export const RENAME = 'Push under a different name'
export const RETRY = 'Retry delivery'
export const RECONNECT = 'Reconnect GitHub'
export const RECONNECT_HREF = '?tab=integrations&section=github'
export const NAMING_HREF = '/devtools?tab=settings&section=naming'
/** Workspace settings › Branches & PRs, at "Require a ticket key". */
export const ISSUE_KEYS_HREF = `${NAMING_HREF}&focus=issue-keys`
export const OPEN_NAMING = 'Open Branches & PRs settings'
export const COMMITS_STAY = 'Renaming or retrying pushes the same commits, so GitHub will refuse them again. Set the commit message format — and require a ticket key — in Workspace settings › Branches & PRs, then run the work again.'
export const UNCHECKED = 'Couldn’t check the name right now. GitHub will still have the final say.'

/**
 * `ownBranch`: the Workstream's branch now. A failure under any other name is a rename
 * GitHub refused too. `canRename`: false where the Workstream works on a branch the person
 * chose — Varic does not rename those.
 */
export function failureFace(t: TicketRow, ownBranch: string, canRename = true): FailureFace {
  const kind = t.delivery_failure_kind || ''
  const pending = t.delivery_pending_name || ''
  if (pending) {
    return { lead: 'Pushing as ', name: pending, tail: '…', showsText: false, primary: null, secondary: null, primarySolid: true, pushing: true }
  }
  const tried = t.delivery_tried_name || ''
  const refused = kind === 'branch_refused' || kind === 'push_refused'
  const rename: DeliveryAction | null = canRename ? 'rename' : null
  // The runner's own sentence names the branch that holds the name; the push as it stands
  // would only be refused again, so retry is not offered beside the rename.
  if (kind === 'name_taken') {
    return { lead: t.delivery_note || '', showsText: false, primary: rename ?? 'retry', secondary: null, primarySolid: true, pushing: false }
  }
  const base = { showsText: refused || kind === 'pull_request', primarySolid: true, pushing: false }
  const cause = refused && tried && ownBranch && tried !== ownBranch
    ? { lead: 'GitHub refused ', name: tried, tail: ' too.' }
    : { lead: causeOf(t) }
  // A rule about commit MESSAGES: the commits are made; no name or retry changes them.
  if (kind === 'commit_refused') return { ...base, showsText: true, lead: CAUSE.commit_refused, primary: 'naming', secondary: null }
  if (kind === 'branch_refused' && rename) return { ...base, ...cause, primary: 'rename', secondary: 'retry' }
  if (refused) return { ...base, ...cause, primary: 'retry', secondary: rename }
  if (kind === 'auth') return { ...base, ...cause, primary: 'retry', secondary: 'reconnect' }
  return { ...base, ...cause, primary: 'retry', secondary: null, primarySolid: !!kind && kind !== 'other' }
}

function causeOf(t: TicketRow): string {
  const kind = t.delivery_failure_kind || ''
  return kind && kind !== 'other' && kind !== 'name_taken' ? CAUSE[kind] : (t.delivery_note || '')
}

/** The first line of GitHub's words, for the card's two-line clamp. */
export function firstServerLine(text: string | undefined): string {
  return (text || '').split('\n').find(l => l.trim()) ?? ''
}

/** The quiet sentences under GitHub's words in the side panel, in order. */
export function failureHints(kind: DeliveryFailureKind | undefined, undelivered: number): string[] {
  const out: string[] = []
  if (kind === 'branch_refused') out.push('Retrying pushes the same name, so it will be refused again.')
  if (kind === 'commit_refused') out.push(COMMITS_STAY)
  if (kind === 'auth') out.push('Reconnect GitHub, then retry.')
  if (kind === 'network') out.push('Check this computer’s connection, then retry.')
  if (undelivered > 1) out.push(`This delivers all ${undelivered} undelivered tickets in this Workstream as one pull request.`)
  return out
}

/** Where the editor's name field starts: the name GitHub refused last. */
export function startingName(t: TicketRow, ownBranch: string): string {
  return t.delivery_tried_name || t.runner_branch || ownBranch
}

/** `Push under this name` is pressable. */
export function canSubmit(o: {
  name: string
  startName: string
  checking: boolean
  nameError: string | null
  patternOn: boolean
  patternError: string | null
  sending: boolean
}): boolean {
  const name = o.name.trim()
  if (!name || name === o.startName || o.checking || o.nameError || o.sending) return false
  return !(o.patternOn && o.patternError)
}

function prNumber(url: string): string {
  const m = /\/pull\/(\d+)/.exec(url)
  return m ? `#${m[1]}` : url
}

/**
 * What the panel's live line says once a rename the person sent has come back, or null
 * while it is still pushing. `pattern`: the one they ticked to save, if any. A success
 * never claims the pattern was saved: the server keeps it only if it is still valid.
 */
export function renameOutcome(
  sentName: string,
  t: TicketRow,
  pattern: string | null,
): { ok: boolean; message: string } | null {
  if (t.delivery_pending_name) return null
  if (t.delivery_state === 'delivered') {
    const pr = t.pr_url ? ` Pull request ${prNumber(t.pr_url)} is open.` : ''
    return { ok: true, message: `Delivered as ${sentName}.${pr}` }
  }
  if (t.delivery_state !== 'failed') return { ok: false, message: '' }
  const kind = t.delivery_failure_kind || ''
  const unsaved = pattern ? ' The pattern was not saved.' : ''
  if (t.delivery_tried_name === sentName && (kind === 'branch_refused' || kind === 'push_refused')) {
    return { ok: false, message: `GitHub refused ${sentName} too.${unsaved}` }
  }
  if (t.delivery_tried_name === sentName && kind === 'name_taken') {
    return { ok: false, message: `${t.delivery_note || ''}${unsaved}` }
  }
  if (kind === 'pull_request') {
    return { ok: false, message: `Pushed as ${sentName}, but the pull request didn’t open. Retry delivery to open it.` }
  }
  return { ok: false, message: `Not delivered: ${causeOf(t)}` }
}
