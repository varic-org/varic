// The model a person picked for a chat scope, kept in the page's storage so it survives a tab
// switch and a reload. One entry per project, or per workspace for the workspace's own chat. The
// desktop app's page address changes on each launch, so a RESTART starts with this empty: there
// the chat starts on the model the person last used in that scope (`lastUsed`, `chatState.ts`).
// A convenience only: storage that is unavailable or holds junk reads as nothing kept, and a
// pick this scope can no longer run is dropped by the chat's own `validPick`.
const KEY = 'varic.chat.pick.'

export const pickScope = (projectId: number | null, workspaceId: number | null): string =>
  projectId !== null ? `p${projectId}` : `w${workspaceId ?? ''}`

/** What is kept for `scope`: a model, null for nothing. */
export function keptPick(scope: string): string | null {
  try {
    const v = window.localStorage.getItem(KEY + scope)
    return typeof v === 'string' && v !== '' && v.length <= 200 && !/\s/.test(v) ? v : null
  } catch { return null }
}

export const readPick = (scope: string): string => keptPick(scope) ?? ''

export function writePick(scope: string, model: string): void {
  try { if (model) window.localStorage.setItem(KEY + scope, model) } catch { /* a convenience: nothing to do */ }
}

interface Listed { model?: string; mine?: boolean; project_id?: number | null; latest_activity: string }

/** The model the person's own newest conversation of this scope ran on, '' when it named none;
 *  null when the list holds none of theirs for it. Newest by time: the list comes
 *  pinned first and carries teammates' shared chats, and neither says what they last used. */
export function lastUsed(conversations: Listed[], projectId: number | null): string | null {
  const own = conversations.filter(c => c.mine !== false && (c.project_id ?? null) === projectId)
  if (!own.length) return null
  const at = (c: Listed) => new Date(c.latest_activity).getTime()
  return own.reduce((a, b) => (at(b) > at(a) ? b : a)).model ?? ''
}
