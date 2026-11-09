// The connect page's two pure pieces, kept out of React so node can test them
// (apps/frontend/test/extension_connect.test.mjs — same leaf shape as openInApp.ts). The page
// (pages/ExtensionConnectPage) owns the effect, the timer and the copy; this owns the two
// decisions that would be wrong silently.

/** What the page posts to its own origin, carrying the token. The content script forwards it. */
export const CONNECT_SIGNAL = 'varic-extension-connect'
/** What the content script posts back — only after the worker replied that it stored the token. */
export const CONNECTED_SIGNAL = 'varic-extension-connected'
/** How long the page waits for that reply before saying the extension did not answer. */
export const ACK_MS = 4000

export interface AckEvent {
  source: unknown
  origin: string
  data: unknown
}

/**
 * Is this window message the extension saying it has the token?
 *
 * The page used to say "Extension connected" the instant it had POSTED the token — which,
 * in a profile with no extension at all, was a page confidently reporting a hand-off that
 * nobody received (R245). Now it says so only on this reply. Three checks, all exact: the
 * message came from this window (not a frame), on this origin (not a page that guessed the
 * shape), with the connected source string — not the page's own outgoing `…-connect`, which
 * is one character off and bounces around the same window.
 */
export function isExtensionAck(event: AckEvent, here: { window: unknown; origin: string }): boolean {
  if (event.source !== here.window || event.origin !== here.origin) return false
  return (event.data as { source?: unknown } | null)?.source === CONNECTED_SIGNAL
}

/**
 * ONE ATTEMPT, ONE TOKEN — and it took a module-scoped promise to get there.
 *
 * The mint runs from a `useEffect`, which React.StrictMode (main.tsx) invokes TWICE on every
 * dev mount. The effect's `cancelled` flag cannot help: it gates `setPhase` and the
 * `postMessage`, and by the time it is set the POST has already minted. So a single visit
 * produced two 90-day credentials, exactly one of which was ever presented — and nothing
 * revokes the loser, because a sign-in must never invalidate another browser's token (R202).
 * They only accumulated; a dev database reached 59.
 *
 * Memoising the REQUEST rather than guarding the effect is what makes that correct in both
 * directions: the second effect run awaits the first one's promise instead of minting again,
 * and a genuine second visit is a fresh page load with a fresh module, so it mints as it must.
 * A rejected promise is kept on purpose — both runs then report the same failure rather than
 * one of them silently retrying.
 *
 * KEYED BY A STRING THE PAGE BUILDS — `${mountKey}:${attempt}` (pages/ExtensionConnectPage).
 * The attempt half is what makes "Try again" a real retry: the memo is reused only while
 * the key matches, so StrictMode still mints once per attempt. The mount half is what keeps
 * a module-scoped memo from outliving the page: an SPA navigation away and back is a new
 * mount with a new key, never a hand-off of the promise the last mount made.
 */
// Generic so this leaf owes the API layer nothing — the minted shape is `Minted` in
// services/devtoolsService, and a util importing it would invert the dependency.
let inFlight: { key: string; promise: Promise<unknown> } | null = null

export function mintFor<T>(key: string, mint: () => Promise<T>): Promise<T> {
  if (inFlight === null || inFlight.key !== key) inFlight = { key, promise: mint() }
  return inFlight.promise as Promise<T>
}
