// The workspace a page with no explicit id is about: the joined one the server marks
// `is_active`. `GET /workspaces/` marks the session's choice, else the one a write that names no
// workspace lands in (`_implicit_membership`: the most recent invite, else the first joined), so
// the page, the desktop and every write read ONE rule — none of them guesses its own.
//
// Import-free, so test/active_workspace.test.mjs executes it.

interface Row { id: number; status: string; is_active: boolean }

export function pickActiveWorkspace<W extends Row>(list: W[]): W | null {
  return list.find(w => w.status === 'active' && w.is_active) ?? null
}

/** In-page event: a workspace's name or settings changed here, so lists of them read again. */
export const WORKSPACES_CHANGED = 'varic:workspaces-changed'
