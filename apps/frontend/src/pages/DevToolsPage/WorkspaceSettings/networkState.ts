// Settings › About, for workspace admins (R797 §8, §9): the public IPs to give IT, and the private
// network allowlist the operator set in each server's config. Read-only: nothing here changes it.
// React-free; the view is ServerNetwork.tsx.
//
// Run: npm test -w apps/frontend  (test/server_network.test.mjs)

import type { NetworkWorker, ServerNetwork } from '../../../services/devtoolsService'

export type NetworkState =
  | { kind: 'loading' }
  | { kind: 'hidden' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ServerNetwork }

/** A failed read: 404 (not an admin) and 403 hide the groups; anything else is an error. */
export function failedState(status: number | undefined, message: string): NetworkState {
  return status === 404 || status === 403 ? { kind: 'hidden' } : { kind: 'error', message }
}

/** One row per distinct IP; workers with none share the "Not set" row. */
export interface IpRow { ip: string | null; names: string[]; config_line: string }

export function workerRows(workers: NetworkWorker[]): IpRow[] {
  const rows = new Map<string | null, IpRow>()
  for (const w of workers) {
    const row = rows.get(w.ip)
    if (row) row.names.push(w.name)
    else rows.set(w.ip, { ip: w.ip, names: [w.name], config_line: w.config_line })
  }
  return [...rows.values()].sort((a, b) => (a.ip === null ? 1 : 0) - (b.ip === null ? 1 : 0))
}

export const workersLabel = (names: string[]) => `${names.length === 1 ? 'Worker' : 'Workers'} · ${names.join(', ')}`

/** "VARIC_PUBLIC_IP=<public IP> in /etc/varic/varic.env" → the line to copy, and where it goes. */
export function splitConfigLine(line: string): { line: string; where: string } {
  const at = line.indexOf(' in ')
  return at < 0 ? { line, where: '' } : { line: line.slice(0, at), where: line.slice(at + 4) }
}

/** R824: one warning per worker whose list differs from the app server's; unknown (null) is not one. */
export const listMismatches = (workers: NetworkWorker[]) =>
  workers.filter(w => w.list_matches === false).map(w => `${w.name} has a different list. Set the same one on every server.`)

export const exceptText = (except: string[]) => (except.length ? `except ${except.join(', ')}` : '')

export const NONE_SET = 'None set. Cloud projects reach public addresses only.'
export const SET_HERE = "Set in the server's config. Change it there and restart both servers."
export const NO_WORKER = 'No worker connected yet.'
