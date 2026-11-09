// THE ONE ADDRESS PREDICATE: a connection is a SOURCE when it carries a URL.
//
// The rule is the engine's, byte for byte (`credentials_core/sources.py`: a row survives
// `str(public_config.get('url') or '').strip()`), so the rows this returns true for are
// exactly the rows a step is offered. Two screens read it — the agent node's picker
// (WorkflowsTab/sourcesMode.ts) and the Sources group in Integrations
// (IntegrationsTab/groups.ts) — through THIS function and never a private copy, which is
// what keeps "add one under Sources and it appears on the node" true by construction.
// Not `integration === 'http'`: a github row fails that for the wrong reason and a future
// by-address integration might pass it for none.
//
// A leaf like `apiError.ts`: one type-only import, no react, no service layer.
import type { Connection } from '../services/connectionTypes'

export function isSource(c: Connection): boolean {
  return typeof c.public_config?.url === 'string' && c.public_config.url.trim() !== ''
}
