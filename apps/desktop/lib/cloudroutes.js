// Which hosted paths the cloud view may show, and which hand back to the app's own page.
// lib/cloudview.js is the view; this is the route table it consults. Electron-free.
const paint = require('./cloudview-paint');

// The hosted server's own project list. It is never shown: the app's list is the combined one.
const LIST_PATH = '/devtools/projects';
// The workspace shell (no project open) — the landing. The app's own, like the list.
const HOME_PATH = '/devtools';
const NOT_HTTPS = 'Cloud projects need a Varic server reached over https.';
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

/** A path on the hosted origin (`/…`, with its query and fragment), or null. What the local
 *  page may ask the view to show: never a scheme, a host, userinfo, `//`, or a backslash
 *  (which a browser reads as a slash). The look keys (`vt`, `vp`) carry a listed value or the
 *  path is refused. The result is re-serialised from the parse. */
function cloudPath(raw) {
  if (typeof raw !== 'string' || !raw.startsWith('/') || raw.length > 2000) return null;
  if (raw.includes('//') || raw.includes('\\') || /[\u0000- \u007f]/.test(raw)) return null;
  const base = 'https://hosted.invalid';
  const url = parse(`${base}${raw}`);
  if (!url || url.origin !== base || url.username || url.password || !paint.lookOk(url.searchParams)) return null;
  return `${url.pathname}${url.search}${url.hash}`;
}

/** A workspace list that mixes the team's rows with this computer's: the local page draws
 *  both groups, so the hosted one is never shown in the app. A team row's detail (`agent`), a
 *  team create form (`new`, `add`) and the other settings sections stay hosted. */
function mixedList(q) {
  if (q.has('project_id')) return false;
  const tab = q.get('tab');
  if (tab === 'chat') return true; // the landing chat runs on this computer (lib/cloudchat.js)
  if (tab === 'agents') return !q.has('agent') && !q.has('new');
  // Slack's This computer connection lives in the app's own backend: its page is the app's.
  if (tab === 'integrations') return q.get('section') === 'slack-computer';
  if (tab !== 'settings') return false;
  const section = q.get('section');
  return section === null || (section === 'providers' && !q.has('add'));
}

/** The local page a hosted url hands back to, or null when it is the hosted view's to show.
 *  The project list (not `?new=…`, its create form) and the mixed lists are always the app's
 *  own. The workspace shell (`/devtools`, no project open) is the app's own only when `home` —
 *  at the sign-in gate, where it is where a hosted sign-in lands. Signed in, the cloud
 *  workspace's other pages (Skills, Integrations, Boxes, a team agent…) stay in the view: the
 *  local page has no way to show them. */
function localFor(origin, raw, home = true) {
  const url = parse(raw);
  if (!url || !origin || url.origin !== origin) return null;
  const at = url.pathname.replace(/\/+$/, '');
  if (at === LIST_PATH && !url.searchParams.has('new')) return LIST_PATH;
  if (at !== HOME_PATH) return null;
  if (mixedList(url.searchParams) || (home && !url.searchParams.has('project_id'))) return `${HOME_PATH}${url.search}`;
  return null;
}

/** Is this url one the hosted view hands back to the app's own page (`localFor`)? */
function isListRoute(origin, raw, home = true) {
  return localFor(origin, raw, home) !== null;
}

/** A deep-link destination without `twin`. It named the local copy of a hosted project; there
 *  are no twins any more and the extension still sends the key. */
function withoutTwin(dest) {
  if (typeof dest !== 'string' || !dest.startsWith('/') || dest.startsWith('//')) return dest;
  const url = new URL(dest, 'http://app.invalid');
  if (!url.searchParams.has('twin')) return dest;
  url.searchParams.delete('twin');
  return `${url.pathname}${url.search}`;
}

/**
 * The hosted path for a deep-link destination (what lib/deeplink.js built), or null when the
 * link is the main page's.
 *
 * Every `varic://open?…` is fired by the hosted server's /open page, so a `project_id` in one
 * is the HOSTED server's id — and the local backend's ids also count from 1. So a link naming
 * a project goes to the hosted UI. One naming none is for the project list, and the list is
 * the local page's.
 */
function cloudDestination(dest) {
  const clean = cloudPath(withoutTwin(dest));
  if (!clean) return null;
  const url = new URL(clean, 'http://app.invalid');
  return url.pathname === '/devtools' && url.searchParams.has('project_id') ? clean : null;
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
  parse, decide, allowPermission, hostedOrigin, cloudPath, localFor, isListRoute, withoutTwin, cloudDestination, LIST_PATH, HOME_PATH, NOT_HTTPS,
};
