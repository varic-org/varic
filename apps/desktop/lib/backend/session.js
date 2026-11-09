// The app's own session on the local backend.
//
// The backend has one user and no password. The app that started the server proves itself
// with the host token it started it with (`POST /api/devtools/auth/local-session/`) and gets
// the two cookies a browser sign-in would. They go two places: main-process memory, for the
// calls the app makes itself, and the window's cookie jar, so the page is signed in on load.
//
// Nothing here logs or returns the host token, and the cookies never reach the renderer
// except as cookies. A sign-in that does not yield both is an Error whose message is the
// sentence the window shows.
const NAMES = ['sessionid', 'csrftoken'];

function _base(baseUrl) {
  return baseUrl.replace(/\/$/, '');
}

// `Set-Cookie` lines -> { name: value }. One cookie per line (never a comma-joined header:
// an `Expires` date carries a comma), attributes after the first ';' ignored, a value's own
// '=' kept, surrounding quotes dropped. A later line for the same name wins, as in a browser.
function parseSetCookies(lines) {
  const jar = {};
  for (const line of lines || []) {
    const pair = String(line).split(';', 1)[0];
    const eq = pair.indexOf('=');
    if (eq <= 0) continue;
    const name = pair.slice(0, eq).trim();
    let value = pair.slice(eq + 1).trim();
    if (value.length > 1 && value.startsWith('"') && value.endsWith('"')) value = value.slice(1, -1);
    if (name) jar[name] = value;
  }
  return jar;
}

function sessionFromResponse(res) {
  const lines = res.headers && typeof res.headers.getSetCookie === 'function'
    ? res.headers.getSetCookie()
    : [];
  const jar = parseSetCookies(lines);
  for (const name of NAMES) {
    // A value that could not sit in a Cookie header is refused, not forwarded.
    if (!jar[name] || /[\s;,]/.test(jar[name])) {
      throw new Error(`The local server signed the app in without a usable "${name}" cookie.`);
    }
  }
  return { sessionid: jar.sessionid, csrftoken: jar.csrftoken };
}

async function signIn(baseUrl, hostToken, fetchFn = fetch) {
  let res;
  try {
    res = await fetchFn(`${_base(baseUrl)}/api/devtools/auth/local-session/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Varic-Host-Token': hostToken },
      body: '{}',
    });
  } catch (e) {
    throw new Error(`The app could not reach the local server to sign in (${e && e.message}).`);
  }
  if (!res.ok) throw new Error(`The local server refused the app's sign-in (HTTP ${res.status}).`);
  return sessionFromResponse(res);
}

// Headers for a call the app makes as the signed-in user. Origin and Referer are what the
// page itself would send; Django's CSRF check compares them with the host.
function authHeaders(baseUrl, session) {
  const origin = _base(baseUrl);
  return {
    Cookie: `sessionid=${session.sessionid}; csrftoken=${session.csrftoken}`,
    'X-CSRFToken': session.csrftoken,
    Origin: origin,
    Referer: `${origin}/`,
  };
}

// What goes in the window's jar (Electron `session.cookies.set`). No `expirationDate`: both
// are session cookies, gone with the app — it signs in again at every launch. `sessionid`
// is httpOnly, as Django sets it; `csrftoken` is not, because the page reads it to send
// X-CSRFToken. sameSite 'lax' is Django's default for both.
function windowCookies(baseUrl, session) {
  const url = `${_base(baseUrl)}/`;
  return [
    { url, name: 'sessionid', value: session.sessionid, path: '/', httpOnly: true, sameSite: 'lax' },
    { url, name: 'csrftoken', value: session.csrftoken, path: '/', httpOnly: false, sameSite: 'lax' },
  ];
}

// Cookies ignore the port, so one left by an earlier run on another port would be sent to
// this server too. Remove both names for this host first, then set this run's.
async function setWindowCookies(win, baseUrl, session) {
  const cookies = win.webContents.session.cookies;
  const specs = windowCookies(baseUrl, session);
  for (const spec of specs) await cookies.remove(spec.url, spec.name);
  for (const spec of specs) await cookies.set(spec);
}

module.exports = { parseSetCookies, sessionFromResponse, signIn, authHeaders, windowCookies, setWindowCookies };
