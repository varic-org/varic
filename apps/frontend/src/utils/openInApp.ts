// Opening the desktop app from a web page. Every page that does it — the build hand-off
// (OpenInAppPage) and the extension connect page — builds the url HERE and shares one
// settle window, so there is exactly one scheme rule in the frontend (`appScheme`) and one
// answer to "how long before we admit nothing opened".
//
// WHY A TIMER AND NOT A RESULT. No browser will tell a page whether a custom-scheme
// navigation found a handler — there is no event, no promise, no error. Every product that
// does this (Zoom, Slack, Linear) fires the scheme and then reveals the fallback on a
// timer, and the honest reading of the timer is "you are still here, so it probably did not
// work" — never "the app is missing".
//
// THE QUERY IS FORWARDED VERBATIM, on purpose. Filtering it here would be a second allowlist
// in a second language that can disagree with the one that matters. The desktop's
// lib/deeplink.js is the boundary — it is what a hostile page actually reaches — so it owns
// the rules and drops what it does not trust. This module is a courier.
//
// WHAT THE PAGE PRINTS IS A SEPARATE DECISION. /open is a signed-out first-party page, and
// a link can carry any text at all — so printing `origin` or `run` as they came would put a
// stranger's sentence under our logo. `displayableOrigin` / `displayableRun` below answer
// "may this be shown", with the SAME shape the desktop parser accepts (R244), and nothing
// else. That does duplicate the origin rule in a second language; the tests on both sides
// (open_in_app.test.mjs here, apps/desktop/test/deeplink.test.js there) are the link.
//
// A leaf: no react, no router, no service layer — a string in, a string out
// (apps/frontend/test/open_in_app.test.mjs). The React half is hooks/useOpenInApp.ts.

export const SETTLE_MS = 2000

type Config = Window['__VARIC_CONFIG__']
const runtimeConfig = (): Config => (typeof window !== 'undefined' ? window.__VARIC_CONFIG__ : undefined)

/** The scheme of THIS server's desktop app: `desktopScheme` in /config.js (40-varic-site.sh,
 *  from VARIC_DESKTOP_SCHEME) — `varic-uat` on the staging server, whose app (Varic UAT) installs
 *  beside Varic — else `varic`. Only a Varic app's shape is ever fired. */
export function appScheme(config: Config = runtimeConfig()): string {
  const v = config?.desktopScheme
  return typeof v === 'string' && /^varic(-[a-z0-9]+)*$/.test(v) ? v : 'varic'
}

/** The scheme url for a query. Accepts both shapes callers have on hand — `location.search`
 *  (leading `?`) and `URLSearchParams.toString()` (none) — and strips exactly one `?`. */
export function schemeUrl(query: string, config: Config = runtimeConfig()): string {
  const q = query.startsWith('?') ? query.slice(1) : query
  const base = `${appScheme(config)}://open`
  return q ? `${base}?${q}` : base
}

/** "Open in Varic app" on a server's own page: asks the app to connect to `origin` (the
 *  app judges it and confirms natively; apps/desktop/lib/deeplink.js `parseConnect`) and to
 *  open that server's side, on `workspace` when one is named. */
export function connectUrl(origin: string, config: Config = runtimeConfig(), workspace?: number): string {
  const query = new URLSearchParams({ server: origin, ...(workspace ? { workspace: String(workspace) } : {}) })
  return `${appScheme(config)}://connect?${query}`
}

/** GitHub's answer handed to the app, which finishes the connection on its own sign-in
 *  (apps/desktop/lib/deeplink.js `parseGithub`). `query` is `resumeQuery`'s. */
export function githubUrl(query: string, config: Config = runtimeConfig()): string {
  return `${appScheme(config)}://github?${query}`
}

// IDENTICAL to `isOrigin` in apps/desktop/lib/deeplink.js: scheme + lowercase DNS-shaped
// host (labels of 1–63 [a-z0-9-], no leading/trailing hyphen, no empty label) + optional
// port, ≤200 chars, and a present port must be 1..65535. Change one, change both.
const ORIGIN =
  /^https?:\/\/[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::(\d{1,5}))?$/
const RUN = /^[A-Za-z0-9_-]{1,64}$/

/** The origin, if it has the exact shape the desktop parser accepts; else null — not shown. */
export function displayableOrigin(v: string | null): string | null {
  if (v === null || v.length > 200) return null
  const m = ORIGIN.exec(v)
  if (!m) return null
  if (m[1] === undefined) return v
  const port = Number(m[1])
  return port >= 1 && port <= 65535 ? v : null
}

/** The run id, if it has the exact shape the desktop parser accepts; else null — not shown. */
export function displayableRun(v: string | null): string | null {
  return v !== null && RUN.test(v) ? v : null
}
