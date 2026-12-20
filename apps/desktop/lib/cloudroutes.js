// Which hosted paths the team page (lib/cloudview.js) may show, and its one door back to this
// computer's own page. Electron-free.
const paint = require('./cloudview-paint');

// The hosted project list: where the create wizard draws over (lib/cloudview.js `isWizard`).
const LIST_PATH = '/devtools/projects';
// A team workspace's Home.
const HOME_PATH = '/devtools';
// The team page's "This computer" door: never served, the shell takes it (cloud-preload.js).
const PERSONAL_PATH = '/this-computer';
// The team page's workspace button: never served, the shell draws the menu (lib/workspacemenu.js).
const MENU_PATH = '/workspace-menu';
// This computer's page where a new workspace is made (frontend NEW_WORKSPACE_PATH).
const NEW_WORKSPACE_PATH = '/workspaces/new';
const NOT_HTTPS = 'Team workspaces need a Varic server reached over https.';
const LOOPBACK = ['127.0.0.1', 'localhost'];
// The view's permissions: the microphone and copy-to-clipboard, for the hosted origin only.
const PERMISSIONS = ['media', 'clipboard-sanitized-write'];

function parse(raw) {
  try {
    return new URL(String(raw));
  } catch {
    return null;
  }
}

/** The origin this window is locked to, or null when the configured server is not one it may
 *  show: https, or plain http on this machine (a dev server). Never one carrying userinfo. */
function hostedOrigin(apiUrl) {
  const url = parse(apiUrl);
  if (!url || url.username || url.password) return null;
  if (url.protocol === 'https:') return url.origin;
  if (url.protocol === 'http:' && LOOPBACK.includes(url.hostname)) return url.origin;
  return null;
}

// Room for a 120-character workspace name percent-encoded twice (a `name` inside a `next`).
const PATH_MAX = 4000;

/** A path on the hosted origin (`/…`, with its query and fragment), or null. What the local
 *  page may ask the view to show: never a scheme, a host, userinfo, `//`, or a backslash
 *  (which a browser reads as a slash). The look keys (`vt`, `vp`) carry a listed value or the
 *  path is refused. The result is re-serialised from the parse. */
function cloudPath(raw) {
  if (typeof raw !== 'string' || !raw.startsWith('/') || raw.length > PATH_MAX) return null;
  if (raw.includes('//') || raw.includes('\\') || /[\u0000- \u007f]/.test(raw)) return null;
  const base = 'https://hosted.invalid';
  const url = parse(`${base}${raw}`);
  if (!url || url.origin !== base || url.username || url.password || !paint.lookOk(url.searchParams)) return null;
  return `${url.pathname}${url.search}${url.hash}`;
}

/** Is this url the team page's door back to this computer's workspaces (`PERSONAL_PATH`)? */
function isPersonalDoor(origin, raw) {
  const url = parse(raw);
  return !!url && !!origin && url.origin === origin && url.pathname.replace(/\/+$/, '') === PERSONAL_PATH;
}

/** Where the workspace button is, `{ x, y, w, h }` in the page's own pixels, when `raw` is the
 *  team page's workspace-menu door; else null. */
function menuDoor(origin, raw) {
  const url = parse(raw);
  if (!url || !origin || url.origin !== origin || url.pathname !== MENU_PATH) return null;
  const n = (key) => Math.min(Math.max(Math.round(Number(url.searchParams.get(key))) || 0, 0), 10000);
  return { x: n('x'), y: n('y'), w: n('w'), h: n('h') };
}

/**
 * The hosted path for a deep-link destination (what lib/deeplink.js built), or null when the
 * link is the main page's.
 *
 * Every `varic://open?…` is fired by the hosted server's /open page, so a `project_id` in one
 * is the HOSTED server's id — and the local backend's ids also count from 1. So a link naming
 * a project goes to the team page, and so does the browser extension's Connect (`siteorigins`):
 * the extension works with team workspaces alone. One naming neither is this computer's.
 */
function cloudDestination(dest) {
  const clean = cloudPath(dest);
  if (!clean) return null;
  const url = new URL(clean, 'http://app.invalid');
  const project = url.pathname === '/devtools' && url.searchParams.has('project_id');
  return project || url.searchParams.get('section') === 'siteorigins' ? clean : null;
}

/** What to do with a url the hosted page wants to go to: 'allow' it in the window, hand it
 *  to the 'external' browser, or 'deny' it. The PARSED origin is compared, never a prefix:
 *  `https://uat.varic.ai.evil.com` and `https://uat.varic.ai@evil.com` are other sites. */
function decide(origin, raw) {
  const url = parse(raw);
  if (!url) return 'deny';
  const web = url.protocol === 'https:' || url.protocol === 'http:';
  if (web && url.origin === origin) return 'allow';
  return url.protocol === 'https:' ? 'external' : 'deny';
}

/** Whether the hosted page may have `permission`. The microphone alone, never the camera. */
function allowPermission(origin, permission, requestingUrl, mediaTypes) {
  if (!PERMISSIONS.includes(permission) || decide(origin, requestingUrl) !== 'allow') return false;
  if (permission !== 'media') return true;
  return Array.isArray(mediaTypes) && mediaTypes.length > 0 && mediaTypes.every((t) => t === 'audio');
}

module.exports = {
  parse, decide, allowPermission, hostedOrigin, cloudPath, isPersonalDoor, menuDoor, cloudDestination, LIST_PATH, HOME_PATH, PERSONAL_PATH, NEW_WORKSPACE_PATH, NOT_HTTPS,
};
