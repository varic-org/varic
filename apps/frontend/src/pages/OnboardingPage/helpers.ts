// Constants mirrored from the server, plus `slugify`. The leaf of this
// family: it imports nothing else from it, so no sibling that shares it can build a cycle.
import type { WorkspaceSearchResult } from '../../services/devtoolsService'

type WorkspaceHit = WorkspaceSearchResult

/**
 * Mirrors `WorkspaceSearchOut` — deliberately thin. A search hit is a stranger's view of
 * a workspace: no members, no owner, a bucketed count.
 */

// Matches SEARCH_MIN_CHARS on the server, which returns [] below it. Enforcing it here too
// is not belt-and-braces — it's what lets us say "type at least 3" instead of rendering an
// empty result for a query the server never actually ran.
const SEARCH_MIN_CHARS = 3
const SEARCH_DEBOUNCE_MS = 250

// WORKSPACE_SLUG_RE from devtools/api/__init__.py. Duplicated so a malformed address is named before
// the round trip; the server stays the authority on collisions and reserved words.
const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$/

/**
 * Mirrors `_slugify_workspace`. The server would derive this itself if we sent no slug, but
 * this screen shows the address before the user commits — so we send exactly what they read,
 * and let a 409 name the collision rather than silently handing them a different address
 * than the one on screen.
 */
function slugify(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-')
    .split('-').filter(Boolean).join('-')
    .slice(0, 32).replace(/-+$/, '')
}

export type { WorkspaceHit }
export { SEARCH_MIN_CHARS, SEARCH_DEBOUNCE_MS, SLUG_RE, slugify }
