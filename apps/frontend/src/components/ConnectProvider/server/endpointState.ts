// The "Your server" screen's decision layer (ServerPane and the provider cards render what this module decides):
// which of the views the pane is in, and whether Test may fire. Pure on purpose,
// testable without a DOM, per the rulebook's "no vitest outside apps/frontend's node --test"
// line — the pure-leaf shape endpointChecks.ts beside it has too.
//
// A REACT-FREE LEAF with one type-only import, so esbuild strips the types and node's
// built-in runner executes the real code rather than asserting over source text.

import type { EndpointStatus } from '../../../services/endpointTypes'
import type { EndpointScope } from '../../../services/endpointService'

/**
 * What the pane is showing.
 *
 * `load_error` and `disconnected` are NOT the same thing and must not be folded together —
 * "this project has no server" is a finished answer with a next step, while "we could not
 * ask" is a question. Showing the connect form on a failed GET would invite a save whose
 * outcome nobody can see.
 */
export type EndpointView =
  | { kind: 'loading' }
  | { kind: 'load_error' }
  | { kind: 'disconnected' }
  | {
      kind: 'connected'
      host: string
      models: string[]
      /** The subset of `models` the server said can only embed — bare ids, same spelling.
       *  Empty means the server classified nothing, which is every model usable. The list
       *  surface reads it per row, so it is always a list and never absent. */
      embeddingModels: string[]
      /** The server's answer about tools — `'tools'` / `'no-tools'` / `'unknown'`, or `''`
       *  for a connection stored before the probe asked. Carried rather than reduced to a
       *  boolean, because the two unknowns and the "no" are three states and a boolean can
       *  only hold two — which is how "we could not ask" becomes "it cannot". */
      toolSupport: string
      tokenSet: boolean
    }

export interface ProbeMessage {
  tone: 'ok' | 'error'
  text: string
}

/**
 * The GET's answer → the view. `null` means the call failed, not that nothing is connected.
 */
export function statusToView(status: EndpointStatus | null): EndpointView {
  if (!status) return { kind: 'load_error' }
  if (!status.connected) return { kind: 'disconnected' }
  return {
    kind: 'connected',
    host: status.host,
    models: status.models,
    embeddingModels: status.embedding_models,
    toolSupport: status.tool_support,
    tokenSet: status.token_set,
  }
}

/**
 * The heading over a connected server: the host, which is what the human typed and what they
 * will recognise.
 *
 * The fallback is not decoration. `host` is server-derived (`_host_of` returns '' for an
 * address it cannot parse), and an empty heading over a populated model list would read as a
 * rendering bug rather than as the connection it is.
 */
export function serverHeading(host: string): string {
  return host.trim() || 'Your server'
}

/**
 * Whether Test may fire. THE URL IS THE ONLY FIELD CHECKED HERE, and only for being blank.
 *
 * There is deliberately no shape check: the URL guard lives on the server, it is what the
 * save re-runs, and a second rule written in TypeScript would be a second opinion about the
 * same address — refusing `http://box:11434` for looking wrong while the guard accepts it, or
 * accepting one the guard will reject and calling that a pass. A blank field is the one
 * refusal that needs no judgement.
 *
 * The key is NOT required. A server started without one is a supported configuration; the
 * server's own 401 is what says a key is needed.
 */
export function canTest(url: string): boolean {
  return url.trim().length > 0
}

/** Where a server's key is kept: the project's, this person's own in the desktop app (`onApp`),
 *  or the team's on the Varic server. */
export function keyHome(scope: EndpointScope, onApp: boolean): string {
  if (typeof scope === 'number') return 'for this project'
  return onApp && !('team' in scope) ? 'on this computer, for your work here' : 'on the Varic server for the team'
}
