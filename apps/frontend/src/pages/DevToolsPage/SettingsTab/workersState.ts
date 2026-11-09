// The pure decision behind the Workers pane: what one box's row SAYS. It imports
// nothing from the family, so the pane and its test can both reach it.
//
// Every branch here exists to replace an absence with a sentence. A blank last-seen,
// a blank runtime and a disabled box all render as "nothing", and "nothing" is exactly
// the answer that sent two live projects into a two-day spinner. If this file cannot
// name the state, the pane must not pretend to.

import type { WorkerHost } from '../../../services'

// A live box writes `last_seen_at` at most once per five minutes — the auth path
// coarsens it, so a poll loop does not put a row write in front of every request. The
// liveness window must therefore clear that coarsening with room to spare, or a healthy
// box reads as offline for most of every interval.
const LIVE_WINDOW_MS = 6 * 60_000

type Tone = 'success' | 'danger' | 'muted'

interface WorkerRow {
  id: number
  name: string
  status: string
  statusTone: Tone
  lastSeen: string
  runtime: string
  disk: string
  kinds: string
  note: string
}

const ago = (ms: number): string => {
  if (ms < 60_000) return 'just now'
  const minutes = Math.floor(ms / 60_000)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.floor(hours / 24)}d ago`
}

/** One box, as a row a human can act on. `now` is passed in so this stays pure. */
const workerRow = (host: WorkerHost, now: number): WorkerRow => {
  const seenAt = host.last_seen_at ? Date.parse(host.last_seen_at) : null
  const live = seenAt !== null && now - seenAt < LIVE_WINDOW_MS
  const kinds = host.work_kinds.length ? host.work_kinds.join(', ') : 'none'

  const status =
    !host.enabled ? 'Disabled'
    : seenAt === null ? 'Never connected'
    : live ? 'Online'
    : 'Offline'
  const statusTone: Tone = status === 'Online' ? 'success' : status === 'Offline' ? 'danger' : 'muted'

  // Observed columns are only ever written by the box itself, so before the first
  // check-in they are empty by construction — print the em dash rather than a gap that
  // reads as "zero disk".
  const runtime = [host.container_runtime, host.runtime_version].filter(Boolean).join(' ') || '—'
  const disk = seenAt === null || !host.disk_free_gb ? '—' : `${host.disk_free_gb} GB free`

  // Most specific answer wins: what the box itself reported, then the two ways an
  // operator's own configuration makes a connected box do nothing, then the install hint.
  const note =
    host.last_error ? host.last_error
    : !host.enabled ? 'This worker is connected but disabled — it is claiming no work.'
    : seenAt === null ? 'Install the host agent on this machine with the token above.'
    : !host.work_kinds.length ? 'No work kinds assigned — this worker will never claim anything.'
    : ''

  return {
    id: host.id,
    name: host.name,
    status,
    statusTone,
    lastSeen: seenAt === null ? 'Never' : ago(now - seenAt),
    runtime,
    disk,
    kinds,
    note,
  }
}

/**
 * What to say instead of the fleet. `null` means there is nothing to say.
 *
 * Two of these are not failures, and printing them in red would be the lie:
 *
 * 409 is NO DEPLOYMENT — this app is not connected to one, so there are no boxes to have.
 * That is an absence, not an empty list: a blank fleet would draw a page for machines that
 * were never possible. The orchestrator raises it (`web_workers.py`) rather than proxying
 * a bare request that would come back 401 and bounce the user to the login form.
 *
 * 403 is a non-administrator: the fleet is deployment-wide, so being refused is correct
 * and deserves that sentence rather than a red "something went wrong".
 */
const fleetMessage = (status: number): string | null => {
  if (!status) return null
  if (status === 409) {
    return 'You’re not signed in to varic, so there are no workers to show. Sign in and they appear here.'
  }
  if (status === 403) {
    return 'All workers is a view for varic staff: every worker, in every workspace. Your workspace’s workers are under Worker.'
  }
  return "Couldn't load the workers. Refresh to try again."
}

export type { WorkerRow, Tone }
export { workerRow, fleetMessage, LIVE_WINDOW_MS }
