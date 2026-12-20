// The team server's sign-in, as the shell knows it. Team workspaces only: this computer's own
// workspaces need no account (lib/cloudview.js is the team page; lib/workspaces.js the list).
//
// The sign-in itself is the hosted server's session cookie, in the cloud view's partition. It
// is asked about HERE, in the main process, and what leaves this file is a state or a few
// strings (`account`) — never a cookie, never a token.
//
// One fact the cookie jar cannot give is kept in the server's own profile dir: "this profile has
// signed in to this server before". The switcher uses it to offer "Sign in to see your team
// workspaces" rather than nothing (a person who never joined a team sees no Teams group).
const fs = require('fs');
const path = require('path');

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

/** Signed in to this server at least once. A sign-out keeps it: the person still has a team. */
function remember(appDir) {
  note(appDir, { signedIn: true });
}

/** An invitation's link opened this app: whoever accepted it has an account and a workspace
 *  there, signed in here yet or not. */
const wasInvited = (appDir) => readFlag(appDir).invited === true;
const rememberInvited = (appDir) => note(appDir, { signedIn: true, invited: true });

function note(appDir, facts) {
  const was = readFlag(appDir);
  if (Object.keys(facts).every((k) => was[k] === facts[k])) return;
  fs.mkdirSync(appDir, { recursive: true });
  fs.writeFileSync(flagPath(appDir), `${JSON.stringify({ ...was, ...facts })}\n`);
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

  // Who is signed in and the team workspaces they joined: `{ state, email, workspaces }`.
  // `state` is me()'s; the rest is empty unless 'in'. `unread`: the workspaces could not be read,
  // which is not having none.
  async function account() {
    const who = await me();
    if (who.state !== 'in') return { state: who.state, email: '', workspaces: [] };
    let workspaces = [];
    let unread = true;
    try {
      const res = await get('/api/devtools/workspaces/');
      const rows = (res.ok ? await res.json() : null).filter((w) => w && Number.isSafeInteger(w.id) && w.id > 0 && (w.status === 'active' || w.status === 'invited'));
      workspaces = rows.map((w) => ({ id: w.id, name: text(w.name), slug: text(w.slug), active: w.is_active === true, invited: w.status === 'invited' }));
      unread = false;
    } catch { /* the names are labels; the account stands without them */ }
    return { state: 'in', email: text(who.me.email) || text(who.me.username), workspaces, ...(unread ? { unread } : {}) };
  }

  // A change, sent as the hosted page itself sends one: the CSRF cookie's value in a header.
  // Null when the server handed out no token to send; throws when it cannot be reached.
  async function send(method, pathname, body, timeoutMs = TIMEOUT_MS) {
    await get('/api/devtools/csrf/');
    const [csrf] = await ses().cookies.get({ url: origin, name: 'csrftoken' });
    if (!csrf) return null;
    return ses().fetch(`${origin}${pathname}`, {
      method, credentials: 'include', redirect: 'error', signal: AbortSignal.timeout(timeoutMs),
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

module.exports = { everSignedIn, remember, wasInvited, rememberInvited, hosted, FLAG_FILE, UNREACHABLE };
