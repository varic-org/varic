// `GET /providers/` for a scope, read ONCE for every picker that asks: a harness editor mounts
// five on one project, and each asked for itself. The answer is kept for a few seconds, and
// dropped the moment a key is connected, replaced, removed or checked (`HoldersRow`).
//
// The API client is imported when a read is first made, never with the picker (`useGateway`).
import type { ProvidersView } from '../../providers/types'

const LIFE_MS = 5000
const reads = new Map<string, { at: number; view: Promise<ProvidersView> }>()

export function providersFor(scopeId: string, scope: { projectId: number } | { workspaceId: number }): Promise<ProvidersView> {
  const held = reads.get(scopeId)
  if (held && Date.now() - held.at < LIFE_MS) return held.view
  const view = import('../../services/providersService').then(m => m.providersService.list(scope))
  reads.set(scopeId, { at: Date.now(), view })
  // A read that failed is asked again by the next picker, not remembered.
  view.catch(() => { if (reads.get(scopeId)?.view === view) reads.delete(scopeId) })
  return view
}

/** A key changed: what was read speaks for the old one. */
export const forgetProviders = () => reads.clear()
