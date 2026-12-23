// Facts about where this page is running: the hosted web build, a self-hosted server, the
// desktop app's cloud window, or the desktop app itself.

// HOST-fact: can this host only HAND OUT varic rather than run it — i.e. is it the hosted
// web build? Named for the one place it is asked (RequireDesktopApp) so the router reads
// as a statement rather than a negation.
//
// A self-hosted server runs with VARIC_WEB_OPERATOR=1 (R445): it has no desktop app
// in front of it, so the browser IS the operator. That lifts this gate ONLY — it does not
// make the web build the desktop app.
export function isDistributionOnlyHost(): boolean {
  if (isWebOperatorHost()) return false
  return !isAppBackendHost()
}

// SERVER-fact: is this web app served by a self-hosted server (R445)? Asked by the router
// too, so a direct visit to /get-varic there lands in the app instead of a download page.
// Run-time, from /config.js (the web image writes it from VARIC_WEB_OPERATOR at start), so
// varic.ai and a self-host run the same image (R450); VITE_VARIC_WEB_OPERATOR=1 still lifts
// it for a dev server. The desktop app's cloud window is the same case: the browser IS the
// operator there too, so it reads as one — the same two routes move, and nothing else does.
export function isWebOperatorHost(): boolean {
  return import.meta.env.VITE_VARIC_WEB_OPERATOR === '1' || isWebOperatorConfig() || isCloudWindowHost()
}

function isWebOperatorConfig(): boolean {
  return typeof window !== 'undefined' && window.__VARIC_CONFIG__?.webOperator === true
}

// SERVER-fact: is this a trial server, plain HTTP on its IP (`install.sh --trial`)? From
// /config.js, which the web image writes `trial: true` into under VARIC_TRIAL=1.
export function isTrialServer(): boolean {
  return typeof window !== 'undefined' && window.__VARIC_CONFIG__?.trial === true
}

// HOST-fact: is this hosted page inside the desktop app's cloud window? That window's preload
// sets this ONE inert boolean and nothing else (apps/desktop/lib/cloud-preload.js) — no bridge, no
// API base — so every desktop fact here stays false and the page takes the web path.
// A PRODUCT gate, not a security boundary: any script can set it, and all it lifts is the
// "get the app" redirect in front of screens the signed-in session already answers for.
export function isCloudWindowHost(): boolean {
  return typeof window !== 'undefined' && window.varicCloudWindow === true
}

// HOST-fact: is the signed-in user this install's ONE fixed user? The backend inside the
// desktop app says so on the index.html it serves (core/desktop_spa.py): the app signed that
// user in and no form can do it again, so signing out would leave a login page with no way
// back. Never set on the web, where sign-out is a real act.
export function isFixedUserHost(): boolean {
  return typeof window !== 'undefined' && window.__VARIC_FIXED_USER__ === true
}

// HOST-fact: is this the desktop app? THE desktop check. Said twice, by the two things that
// know: the shell names its backend on the bridge, and that backend marks the page it serves
// — so it also holds for an ordinary browser pointed at the app's backend, which has no
// bridge. The backend keeps every project secret itself, over HTTP, and the shell seals none.
export function isAppBackendHost(): boolean {
  return typeof window !== 'undefined' && (window.varic?.backend === 'django' || isFixedUserHost())
}

// A personal workspace's page inside the desktop app, whose runner the shell supervises: the
// narrow one — it means "the supervisor IPC bridge is reachable", which an ordinary browser on
// the app's backend does not have. Everything else goes through the HTTP path.
export function isLocalDesktopRunner(): boolean {
  return isAppBackendHost() && !!window.varic
}
