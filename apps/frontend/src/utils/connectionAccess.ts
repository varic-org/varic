// WHETHER THIS PERSON MAY USE A CONNECTION — the one place the served answer is read.
//
// A connection can be limited to chosen people. The server decides who (`can_use`), and a row
// its reader may not use arrives stripped of its details. Every picker reads the answer
// through here, so a list cannot offer a row the next request would refuse.
//
// Choosing people is a Cloud workspace's feature. `accessHere` is the one test of that, and
// every caption and marker asks through it, so a Local workspace never shows one.
//
// No react, no service layer.
import type { Connection } from '../services/connectionTypes'
import { isAppBackendHost } from './runnerStatus'

type Row = Pick<Connection, 'can_use' | 'access'>

/** An older server that omits the field reads as usable. */
export function canUse(c: Row): boolean {
  return c.can_use !== false
}

export function usable<T extends Row>(cs: T[]): T[] {
  return cs.filter(canUse)
}

/** Whether this workspace has people to choose between at all. */
export const accessHere = (): boolean => !isAppBackendHost()

/** Limited to chosen people, whoever is reading. Never in a Local workspace. */
export function isLimited(c: Row): boolean {
  return accessHere() && c.access === 'restricted'
}

/** The same answer for a row that carries it as a flag (an agent's sources). */
export const limitedHere = (limited: boolean | undefined): boolean => accessHere() && limited === true

// ── an answer this reader may not see ─────────────────────────────────────────
// The server blanks it and names the connections in `hidden_by`; the client never decides.

/** `A`, `A and B`, `A, B and C`, `A, B and 2 more`. */
export function nameList(names: string[]): string {
  if (names.length <= 2) return names.join(' and ')
  if (names.length === 3) return `${names[0]}, ${names[1]} and ${names[2]}`
  return `${names[0]}, ${names[1]} and ${names.length - 2} more`
}

export type HiddenKind = 'reply' | 'waiting' | 'answer' | 'step' | 'banner'

/** The sentence in the hidden answer's own place. */
export function hiddenSentence(names: string[], kind: HiddenKind): string {
  const used = `${nameList(names)}, which ${names.length > 1 ? 'are' : 'is'} limited to chosen people`
  switch (kind) {
    case 'reply': return `This reply used ${used}, so it isn't shown to you.`
    case 'waiting': return `This reply is waiting on an approval and used ${used}, so only they can see and answer it.`
    case 'answer': return `This answer used ${used}, so it isn't shown to you.`
    case 'step': return `This step or one before it used ${used}, so it isn't shown to you.`
    case 'banner': return `Why it failed isn't shown to you: a step used ${used}.`
  }
}

/** The short forms, for one-line slots. */
export const HIDDEN = {
  chatDone: (names: string[]) => `Used ${nameList(names)} · not shown to you`,
  chatFailed: 'Failed · not shown to you',
  outcome: 'Answer not shown to you',
  stepSuffix: ' · not shown to you',
  reason: 'Reason not shown to you',
  approvalGone: 'You can no longer answer this — it used a connection limited to chosen people.',
}

export const isHidden = (x: { hidden_by?: string[] }): boolean => (x.hidden_by?.length ?? 0) > 0
