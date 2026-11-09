// The app's sign-in on the local backend: the two cookies out of a real Set-Cookie
// response, the headers the app's own calls carry, and what is put in the window's jar.
const { test } = require('node:test');
const assert = require('node:assert');

const session = require('../lib/backend/session');

const BASE = 'http://127.0.0.1:51234';
const DJANGO = [
  'csrftoken=AbC123xyz; expires=Mon, 04 Oct 2027 10:00:00 GMT; Max-Age=31449600; Path=/; SameSite=Lax',
  'sessionid=s3ss10n.key_value; expires=Mon, 19 Oct 2026 10:00:00 GMT; HttpOnly; Max-Age=1209600; Path=/; SameSite=Lax',
];

function response(lines, { ok = true, status = 200 } = {}) {
  const headers = new Headers();
  for (const line of lines) headers.append('Set-Cookie', line);
  return { ok, status, headers };
}

test('both cookies come out of what Django really sends, attributes and commas ignored', () => {
  assert.deepEqual(session.sessionFromResponse(response(DJANGO)), {
    sessionid: 's3ss10n.key_value', csrftoken: 'AbC123xyz',
  });
});

test('parsing keeps a value\'s own "=", drops quotes, skips junk, and the last line wins', () => {
  assert.deepEqual(
    session.parseSetCookies(['a=b=c; Path=/', 'q="quoted"', '=novalue', 'noequals', '', 'a=second']),
    { a: 'second', q: 'quoted' },
  );
  assert.deepEqual(session.parseSetCookies(undefined), {});
});

test('a missing cookie is an error that names it', () => {
  assert.throws(() => session.sessionFromResponse(response([DJANGO[0]])), /"sessionid" cookie/);
  assert.throws(() => session.sessionFromResponse(response([DJANGO[1]])), /"csrftoken" cookie/);
  assert.throws(() => session.sessionFromResponse(response([])), /cookie/);
  assert.throws(() => session.sessionFromResponse({ headers: {} }), /cookie/);
  assert.throws(() => session.sessionFromResponse(response(['sessionid=; Path=/', DJANGO[0]])), /"sessionid" cookie/);
});

test('a value that could not sit in a Cookie header is refused', () => {
  assert.throws(() => session.sessionFromResponse(response(['sessionid=a b', DJANGO[0]])), /"sessionid" cookie/);
});

test('signIn posts the host token as a header to the one route, and nowhere else', async () => {
  const calls = [];
  const got = await session.signIn(`${BASE}/`, 'HOST-TOKEN', async (url, opts) => {
    calls.push({ url, opts });
    return response(DJANGO);
  });
  assert.deepEqual(got, { sessionid: 's3ss10n.key_value', csrftoken: 'AbC123xyz' });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, `${BASE}/api/devtools/auth/local-session/`);
  assert.equal(calls[0].opts.method, 'POST');
  assert.equal(calls[0].opts.headers['X-Varic-Host-Token'], 'HOST-TOKEN');
  assert.ok(!calls[0].url.includes('HOST-TOKEN'));
  assert.ok(!String(calls[0].opts.body).includes('HOST-TOKEN'));
});

test('a refused sign-in is a sentence with the status and without the token', async () => {
  await assert.rejects(
    session.signIn(BASE, 'HOST-TOKEN', async () => response([], { ok: false, status: 403 })),
    (e) => /refused the app's sign-in \(HTTP 403\)/.test(e.message) && !e.message.includes('HOST-TOKEN'),
  );
  await assert.rejects(
    session.signIn(BASE, 'HOST-TOKEN', async () => { throw new Error('ECONNREFUSED'); }),
    (e) => /could not reach the local server/.test(e.message) && !e.message.includes('HOST-TOKEN'),
  );
});

test('the app\'s own calls carry both cookies, the CSRF header and the page\'s origin', () => {
  assert.deepEqual(session.authHeaders(`${BASE}/`, { sessionid: 'S', csrftoken: 'C' }), {
    Cookie: 'sessionid=S; csrftoken=C',
    'X-CSRFToken': 'C',
    Origin: BASE,
    Referer: `${BASE}/`,
  });
});

test('the window gets two session cookies: sessionid httpOnly, csrftoken readable', () => {
  const specs = session.windowCookies(BASE, { sessionid: 'S', csrftoken: 'C' });
  assert.deepEqual(specs, [
    { url: `${BASE}/`, name: 'sessionid', value: 'S', path: '/', httpOnly: true, sameSite: 'lax' },
    { url: `${BASE}/`, name: 'csrftoken', value: 'C', path: '/', httpOnly: false, sameSite: 'lax' },
  ]);
  for (const spec of specs) assert.ok(!('expirationDate' in spec), 'a session cookie has no expiry');
});

test('stale cookies for the host are removed before this run\'s are set', async () => {
  const ops = [];
  const win = { webContents: { session: { cookies: {
    remove: async (url, name) => { ops.push(['remove', url, name]); },
    set: async (spec) => { ops.push(['set', spec.name, spec.value]); },
  } } } };
  await session.setWindowCookies(win, BASE, { sessionid: 'S', csrftoken: 'C' });
  assert.deepEqual(ops, [
    ['remove', `${BASE}/`, 'sessionid'], ['remove', `${BASE}/`, 'csrftoken'],
    ['set', 'sessionid', 'S'], ['set', 'csrftoken', 'C'],
  ]);
});
