// SIGN IN TO VARIC FIRST. Only a user signed in to the hosted server uses the app; this file
// is what the shell knows about that sign-in, and lib/cloudview.js is what it does about it
// (the hosted /login over the whole window, and no local page behind it).
//
// The sign-in itself is the hosted server's session cookie, in the cloud view's partition. It
// is asked about HERE, in the main process, and what leaves this file is a verdict or three
// strings (`account`) — never a cookie, never a token.
//
// THE OFFLINE RULE needs one fact the cookie jar cannot give: "this profile was signed in the
// last time the server answered". A cookie is the wrong witness — Chromium drops it when it
// expires (so two weeks offline would lock the owner out of the projects on their own disk),
// its name is the hosted server's setting, and a jar that still holds one says nothing about
// whether the server last accepted or refused it. So the shell keeps its OWN fact, in the app
// data dir: written when the server answers 200, removed when it answers 401 and on Log out.
// It is one boolean, plus the id and name of the hosted workspace last active and of the others
// the person is in (offline, the team pass push and the page's header still name them). The
// team's rows noted for offline are lib/teamnote.js's, forgotten with this. Forging it lets someone at this keyboard past the gate while the server
// is unreachable — to local projects their login already reads off the disk.
const fs = require('fs');
const path = require('path');
const { forgetTeam } = require('./teamnote');

const FLAG_FILE = 'cloud-signed-in.json';
const TIMEOUT_MS = 8000;
const UNREACHABLE = 'Your Varic server could not be reached.';

const text = (v) => (typeof v === 'string' ? v : '');

function flagPath(appDir) {
  return path.join(appDir, FLAG_FILE);
}

function readFlag(appDir) {
  try {
    return JSON.parse(fs.readFileSync(flagPath(appDir), 'utf8')) || {};
  } catch {
    return {};
  }
}

function everSignedIn(appDir) {
  return readFlag(appDir).signedIn === true;
}

const ref = (ws) => (ws && Number.isSafeInteger(ws.id) && ws.id > 0 ? { id: ws.id, name: text(ws.name) } : null);

/** The hosted workspace that was active when the server last answered: `{ id, name }` or null.
 *  Offline, the team pass push still names it (lib/teampass.js). */
function lastWorkspace(appDir) {
  return ref(readFlag(appDir).workspace);
}

/** The other hosted workspaces the person was signed in to then: `[{ id, name }]`. Offline,
 *  their agents keep running here, so the push still names them. */
function lastOthers(appDir) {
  const others = readFlag(appDir).others;
  return Array.isArray(others) ? others.map(ref).filter(Boolean) : [];
}

/** Signed in (and, when given, which workspace is active and which others the person is in),
 *  or not. A plain "signed in" keeps what is already noted; signed out forgets it all. */
function remember(appDir, signedIn, workspace, others) {
  if (!signedIn) {
    forgetTeam(appDir);
    return void fs.rmSync(flagPath(appDir), { force: true });
  }
  const ws = workspace ? ref(workspace) : lastWorkspace(appDir);
  const rest = others ? others.map(ref).filter(Boolean) : lastOthers(appDir);
  fs.mkdirSync(appDir, { recursive: true });
  fs.writeFileSync(flagPath(appDir), `${JSON.stringify(ws ? { signedIn: true, workspace: ws, others: rest } : { signedIn: true })}\n`);
}

/**
 * What the window shows first. `state` is what the hosted server said about this profile's
 * sign-in ('in' | 'out' | 'unreachable'), `ever` is the flag above.
 *
 *   'refused'      the configured server is not one the app may show (not https)
 *   'enter'        the app: signed in, or signed in last time and the server is not answering
 *   'sign-in'      the hosted /login, and nothing else
 *   'unreachable'  "Can't reach your Varic server" with Retry, and nothing else
 */
function atLaunch({ origin, state, ever }) {
  if (!origin) return 'refused';
  if (state === 'in') return 'enter';
  if (state === 'out') return 'sign-in';
  return ever ? 'enter' : 'unreachable';
}


/** The hosted server, asked with the partition's cookies. `ses` is that partition's session. */
function hosted(ses, origin) {
  const get = (pathname) => ses().fetch(`${origin}${pathname}`, {
    credentials: 'include', redirect: 'error', headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(TIMEOUT_MS),
  });

  // Is this profile signed in? A server that answers anything but "yes" or "no" did not answer.
  async function me() {
    let res;
    try {
      res = await get('/api/devtools/me/');
    } catch {
      return { state: 'unreachable' };
    }
    if (res.status === 401 || res.status === 403) return { state: 'out' };
    let body = null;
    try { body = res.ok ? await res.json() : null; } catch { /* not JSON */ }
    return body && typeof body === 'object' ? { state: 'in', me: body } : { state: 'unreachable' };
  }

  // Who is signed in, for the page to print: three strings, or null. Offline, `last` (the
  // workspace last active) still names the header and the landing chat.
  async function account(last = null) {
    const who = await me();
    if (who.state === 'unreachable' && last) {
      return { email: '', name: '', workspace: last.name, workspaces: [{ id: last.id, name: last.name, slug: '', active: true }] };
    }
    if (who.state !== 'in') return null;
    let workspace = '';
    let workspaces = [];
    try {
      const res = await get('/api/devtools/workspaces/');
      const joined = (res.ok ? await res.json() : []).filter((w) => w && w.status === 'active');
      const current = joined.find((w) => w.is_active) || {};
      workspace = text(current.name);
      // The header switcher lists them by name: id, name, slug and which is active, nothing else.
      workspaces = joined.filter((w) => Number.isSafeInteger(w.id) && w.id > 0)
        .map((w) => ({ id: w.id, name: text(w.name), slug: text(w.slug), active: w === current }));
    } catch { /* the names are labels; the account stands without them */ }
    return { email: text(who.me.email) || text(who.me.username), name: text(who.me.name), workspace, workspaces };
  }

  // A change, sent as the hosted page itself sends one: the CSRF cookie's value in a header.
  // Null when the server handed out no token to send; throws when it cannot be reached.
  async function send(method, pathname, body) {
    await get('/api/devtools/csrf/');
    const [csrf] = await ses().cookies.get({ url: origin, name: 'csrftoken' });
    if (!csrf) return null;
    return ses().fetch(`${origin}${pathname}`, {
      method, credentials: 'include', redirect: 'error', signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf.value, Origin: origin, Referer: `${origin}/` },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  }

  // End the session on the server if it can be reached, and forget it here whether or not it
  // could: everything the partition stored goes (the cookies, and the hosted page's own notes).
  async function signOut() {
    try {
      await send('POST', '/api/devtools/logout/', {});
    } catch { /* unreachable: the cookie it would have ended is removed below */ }
    await ses().clearStorageData();
  }

  return { me, account, signOut, send };
}

module.exports = { atLaunch, everSignedIn, lastWorkspace, lastOthers, remember, hosted, FLAG_FILE, UNREACHABLE };
