// THE ONE SOURCE PREDICATE: a connection is a SOURCE when it carries a URL, or when it is a
// server Varic RUNS for it (MongoDB's: `public_config.hosted` naming its own integration).
//
// The rule is the engine's, byte for byte (`credentials_core/sources.py` `is_source`, read as
// `address(row) or hosted_id(row)`), so the rows this returns true for are exactly the rows a
// step, a chat turn or an agent is offered. The pickers (WorkflowsTab/sourcesMode.ts,
// ChatTab/chatSources.ts) read it through THIS function and never a private copy. The
// Sources GROUP in Integrations reads `hasAddress` alone: a hosted row is filed under
// Databases, where people look for MongoDB, while it runs as a source.
// Not `integration === 'http'`: a github row fails that for the wrong reason and a future
// by-address integration might pass it for none.
//
// A leaf like `apiError.ts`: one type-only import, no react, no service layer.
import type { Connection } from '../services/connectionTypes'

/** The row's ADDRESS rule: a non-blank `public_config.url`. */
export function hasAddress(c: Connection): boolean {
  return typeof c.public_config?.url === 'string' && c.public_config.url.trim() !== ''
}

/** The id of the server Varic runs for this row, or '' (`credentials_core.sources.hosted_id`). */
export function hostedIdOf(c: Pick<Connection, 'integration' | 'public_config'>): string {
  const hosted = c.public_config?.hosted
  return typeof hosted === 'string' && hosted.trim() !== '' && hosted.trim() === c.integration ? hosted.trim() : ''
}

export function isSource(c: Connection): boolean {
  return hasAddress(c) || hostedIdOf(c) !== ''
}

/** Where a source is: its address's host, or the hosts a server Varic runs connects to. */
export function sourceHost(c: Connection): string {
  if (!hasAddress(c)) return String(c.public_config?.hosts ?? '').trim()
  const url = String(c.public_config.url).trim()
  try { return new URL(url).host || url } catch { return url }
}
