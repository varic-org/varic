/**
 * The tab's SESSION LIST — what the panel opens on, and the one store the PANEL owns.
 *
 * WHY IT IS NOT IN src/background/. It lived there, next to the draft, and the panel
 * imported it across the boundary `src/lanes.ts` exists to describe: *"the panel must not
 * import from src/background: that is where the credential lives"*. Nothing leaked — this
 * module reaches only `chrome.storage.session` — but the guard that was supposed to make
 * that unnecessary to check by hand (`src/tooling/bundleGuard.js`) was only ever run against
 * the CONTENT bundle, so the panel's import was invisible to it. Safe-today-by-inspection is
 * exactly what a structural control is meant to replace, so the module moved to where the
 * rule can be enforced instead of argued: a flat, context-neutral file under `src/`, the
 * same shape as `lanes.ts` and `clientVersion.ts`.
 *
 * WHY THE PANEL OWNS IT AT ALL. The draft is owned by the worker because the CONTENT SCRIPT
 * must not be able to name its own tab. The panel is our own page, already knows which tab
 * it drives, and is the only thing that renames a session or watches its status — routing
 * that through the worker would add a message pair whose only job is to hand a trusted
 * context back its own data.
 *
 * WHY chrome.storage.session. Same reason as the draft: an MV3 worker is killed whenever
 * Chrome feels like it, `session` survives that, dies with the browser, and never touches
 * disk. This holds names, counts and build ids — never marks, never pixels.
 *
 * THE TEARDOWN STAYS WITH THE WORKER. `background/tabSessions.forgetTab` removes this key
 * along with everything else a closed tab drops, and imports `sessionsKey` from here so the
 * key is derived in exactly one place. A storage key duplicated across two modules is how a
 * teardown silently stops matching what it is meant to delete.
 */
const SESSIONS_PREFIX = 'varic_sessions_'

export function sessionsKey(tabId: number): string {
  return `${SESSIONS_PREFIX}${tabId}`
}

export async function loadSessions(tabId: number): Promise<unknown[]> {
  const got = await chrome.storage.session.get(sessionsKey(tabId))
  const value = got[sessionsKey(tabId)]
  return Array.isArray(value) ? value : []
}

export async function saveSessions(tabId: number, sessions: unknown[]): Promise<void> {
  await chrome.storage.session.set({ [sessionsKey(tabId)]: sessions })
}
