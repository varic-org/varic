// A cloud project is renamed and deleted from the app's own list (lib/cloudwrite.js). The
// page names an ACTION and a project id; the shell builds the one request that action is and
// sends it to the hosted server with the sign-in it holds. The page never names a method, a
// path or an address, so there is nothing else on the hosted server it can reach this way.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');

const cloudwrite = require('../lib/cloudwrite');
const { NOT_HTTPS } = require('../lib/cloudview');
const { HOSTED, json, rig } = require('./cloudview_kit');

const CHANNEL = 'cloud-project-write';
const SIGN_IN_FIRST = 'Sign in to Varic first.';
const UNREACHABLE = 'Your Varic server could not be reached.';
const NOT_A_CHANGE = 'That is not a change the app can make to a cloud project.';

// The app with the write channel installed beside the cloud view's own, as main.js does.
async function app(over) {
  const r = await rig(over);
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  const calls = () => r.fetched.map(([url, opts]) => `${opts.method || 'GET'} ${url.slice(HOSTED.length)}`);
  return { ...r, calls, write: (args) => r.channels[CHANNEL](r.page, args) };
}

// ── what may be asked ────────────────────────────────────────────────────────

test('the two changes, and the exact request each one is', () => {
  assert.deepEqual(cloudwrite.request({ action: 'rename', id: 3, name: 'Storefront' }),
    { method: 'PATCH', pathname: '/api/devtools/projects/3/', body: { name: 'Storefront' } });
  assert.deepEqual(cloudwrite.request({ action: 'delete', id: 41 }),
    { method: 'DELETE', pathname: '/api/devtools/projects/41/' });
  // The name is sent as the server would store it; nothing else the page passed rides along.
  assert.deepEqual(cloudwrite.request({ action: 'rename', id: 3, name: '  Storefront ', github_repo: 'evil/repo', path: '/api/devtools/logout/', method: 'POST' }),
    { method: 'PATCH', pathname: '/api/devtools/projects/3/', body: { name: 'Storefront' } });
});

test('anything else is refused: no other action, no id that is not a whole positive number, no empty name', () => {
  const refused = [
    undefined, null, 'delete', 7, [], {},
    { action: 'delete' }, { action: 'delete', id: '3' }, { action: 'delete', id: 0 }, { action: 'delete', id: -3 },
    { action: 'delete', id: 3.5 }, { action: 'delete', id: NaN }, { action: 'delete', id: 2 ** 53 },
    { action: 'delete', id: '3/../../logout' }, { action: 'delete', id: [3] }, { action: 'delete', id: { valueOf: () => 3 } },
    { action: 'rename', id: 3 }, { action: 'rename', id: 3, name: '' }, { action: 'rename', id: 3, name: '   ' },
    { action: 'rename', id: 3, name: 7 },
    { action: 'credentials', id: 3 }, { action: 'DELETE', id: 3 }, { action: 'patch', id: 3, body: { harness_id: '' } },
    { method: 'DELETE', pathname: '/api/devtools/projects/3/' }, { path: '/api/devtools/projects/3/' },
    { action: 'delete', id: 3, agents: 'maybe' }, { action: 'delete', id: 3, agents: 'delete&x=1' }, { action: 'delete', id: 3, agents: null },
  ];
  for (const args of refused) assert.deepEqual(cloudwrite.request(args), { refused: NOT_A_CHANGE }, JSON.stringify(args));
});

test('only what the page itself put on the ask is read: nothing inherited', () => {
  const inherited = Object.create({ action: 'delete', id: 3, name: 'x' });
  assert.deepEqual(cloudwrite.request(inherited), { refused: NOT_A_CHANGE });
  assert.deepEqual(cloudwrite.request(Object.assign(Object.create({ id: 3 }), { action: 'delete' })), { refused: NOT_A_CHANGE });
  assert.deepEqual(cloudwrite.request(Object.assign(Object.create({ name: 'Inherited' }), { action: 'rename', id: 3 })), { refused: NOT_A_CHANGE });
});

test('a name is sent without control characters, and one with nothing to read is refused', () => {
  const sent = (name) => cloudwrite.request({ action: 'rename', id: 3, name });
  assert.deepEqual(sent('Store\u0000front\u0007\u001b[31m\u007f\u0085').body, { name: 'Storefront[31m' });
  assert.deepEqual(sent('\tStore\nfront\r\n').body, { name: 'Storefront' });
  // Joiners inside a name are part of it (an emoji sequence); a name made only of them is not one.
  assert.deepEqual(sent('Team \u{1F469}\u200D\u{1F4BB}').body, { name: 'Team \u{1F469}\u200D\u{1F4BB}' });
  for (const name of ['\u200B', '\u200B\u200C\u200D\u2060\uFEFF', ' \u200B \u0000 ', '\u0000\u0001', '\u00AD']) {
    assert.deepEqual(sent(name), { refused: NOT_A_CHANGE }, JSON.stringify(name));
  }
});

test('a name longer than the server keeps is refused in words that say so', async () => {
  assert.equal(cloudwrite.request({ action: 'rename', id: 3, name: 'x'.repeat(200) }).body.name.length, 200);
  assert.deepEqual(cloudwrite.request({ action: 'rename', id: 3, name: 'x'.repeat(201) }), { refused: 'That name is too long.' });
  // Counted as the server counts: characters, not UTF-16 halves.
  assert.equal(cloudwrite.request({ action: 'rename', id: 3, name: '\u{1F600}'.repeat(200) }).method, 'PATCH');
  const { write, fetched } = await app();
  assert.deepEqual(await write({ action: 'rename', id: 3, name: 'x'.repeat(201) }), { ok: false, error: 'That name is too long.' });
  assert.deepEqual(fetched, []);
});

test('a request that is refused is never sent', async () => {
  const { write, fetched } = await app();
  for (const args of [{ action: 'delete', id: '3/../../logout' }, { action: 'wipe', id: 3 }, undefined]) {
    assert.deepEqual(await write(args), { ok: false, error: NOT_A_CHANGE });
  }
  assert.deepEqual(fetched, []);
});

test('a delete may say what the project\'s agents do, and only that', () => {
  for (const agents of ['delete', 'detach']) {
    assert.deepEqual(cloudwrite.request({ action: 'delete', id: 41, agents }),
      { method: 'DELETE', pathname: `/api/devtools/projects/41/?agents=${agents}` });
  }
});

// ── how it is sent ───────────────────────────────────────────────────────────

test('Delete: the hosted DELETE, with the partition\'s cookies and its CSRF token, and nothing comes back but ok', async () => {
  const { write, calls, fetched, jar } = await app();
  jar.answer = async (_url, opts) => (opts.method === 'DELETE' ? { status: 204, ok: true, json: async () => { throw new Error('no body'); } } : json(200, {}));
  const res = await write({ action: 'delete', id: 3 });
  assert.deepEqual(res, { ok: true });
  assert.deepEqual(calls(), ['GET /api/devtools/csrf/', 'DELETE /api/devtools/projects/3/']);
  const sent = fetched.at(-1)[1];
  assert.equal(sent.credentials, 'include');
  assert.equal(sent.redirect, 'error');
  assert.equal(sent.headers['X-CSRFToken'], 'CSRF');
  assert.equal(sent.headers.Origin, HOSTED);
  assert.equal(sent.headers.Referer, `${HOSTED}/`);
  assert.equal('body' in sent, false);
  assert.ok(!JSON.stringify(res).includes('CSRF'));
  assert.deepEqual(jar.partitions.filter((p) => p !== 'persist:varic-cloud'), [], 'the hosted partition, never the local session');
});

test('Rename: the hosted PATCH carrying the name and nothing else', async () => {
  const { write, calls, fetched, jar } = await app();
  jar.answer = async () => json(200, { id: 3, name: 'Storefront', token: 'SECRET' });
  const res = await write({ action: 'rename', id: 3, name: 'Storefront', harness_id: '' });
  assert.deepEqual(res, { ok: true });
  assert.deepEqual(calls(), ['GET /api/devtools/csrf/', 'PATCH /api/devtools/projects/3/']);
  const sent = fetched.at(-1)[1];
  assert.equal(sent.body, '{"name":"Storefront"}');
  assert.equal(sent.headers['Content-Type'], 'application/json');
  assert.equal(sent.headers['X-CSRFToken'], 'CSRF');
});

// The header switcher: choosing a workspace makes it the hosted session's active one. One
// request, and the page is told to read its team rows again.
test('Activate: one POST to that workspace, and the page reads again', async () => {
  assert.deepEqual(cloudwrite.request({ action: 'activate', id: 7, name: 'x', path: '/api/devtools/logout/' }),
    { method: 'POST', pathname: '/api/devtools/workspaces/7/activate/', body: {} });
  for (const id of [undefined, '7', 0, -1, 2.5, '7/../../logout']) {
    assert.deepEqual(cloudwrite.request({ action: 'activate', id }), { refused: NOT_A_CHANGE }, String(id));
  }
  const { write, calls, sent, jar } = await app();
  jar.answer = async () => json(200, { id: 7, name: 'Acme', is_active: true });
  assert.deepEqual(await write({ action: 'activate', id: 7 }), { ok: true });
  assert.deepEqual(calls(), ['GET /api/devtools/csrf/', 'POST /api/devtools/workspaces/7/activate/']);
  assert.deepEqual(sent.map(([channel]) => channel), ['cloud-changed']);
});

// ── when it does not happen ──────────────────────────────────────────────────

test('the server\'s refusal is the sentence the page is given', async () => {
  const { write, jar, cloud } = await app();
  jar.answer = async (_url, opts) => (opts.method ? json(404, { detail: 'Project not found' }) : json(200, {}));
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: 'Project not found' });
  assert.equal(cloud.admitted(), true);
  // A refusal with no sentence of its own still says what happened.
  jar.answer = async (_url, opts) => (opts.method ? json(500, '<html>') : json(200, {}));
  assert.deepEqual(await write({ action: 'rename', id: 3, name: 'x' }), { ok: false, error: 'Your Varic server did not make that change (HTTP 500).' });
  // The server's sentence is a sentence: a page of text is cut, not passed on whole.
  jar.answer = async (_url, opts) => (opts.method ? json(400, { detail: 'x'.repeat(5000) }) : json(200, {}));
  const { error } = await write({ action: 'delete', id: 3 });
  assert.equal(error.length, 300);
  assert.ok(error.endsWith('…'));
});

test('a project with agents: the server\'s ask comes back as agents, and the choice is sent', async () => {
  const { write, jar, calls } = await app();
  const ask = { detail: '"Shop" has agents: Bot. Delete them with it, or keep them in the workspace without a project.', agents: [{ id: 1, name: 'Bot' }] };
  jar.answer = async (url, opts) => (opts.method === 'DELETE' ? (url.includes('?agents=') ? { status: 204, ok: true } : json(409, ask)) : json(200, {}));
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: ask.detail, agents: true });
  assert.deepEqual(await write({ action: 'delete', id: 3, agents: 'detach' }), { ok: true });
  assert.equal(calls().at(-1), 'DELETE /api/devtools/projects/3/?agents=detach');
  // A choice the server still refuses (an agent is working) is a sentence, not the ask again.
  jar.answer = async (_url, opts) => (opts.method === 'DELETE' ? json(409, { detail: 'Stop the running turn first.', agents: [] }) : json(200, {}));
  assert.deepEqual(await write({ action: 'delete', id: 3, agents: 'delete' }), { ok: false, error: 'Stop the running turn first.' });
});

// 401 and 403 are both how the hosted server says "not signed in" (lib/cloudview.js reads the
// list the same way) — and 403 is also how it refuses a change from someone who IS signed in
// (CSRF, a permission). The server is asked which: the list is read again, and only if THAT
// says signed out is this the sign-in page. Otherwise the refusal is shown as it was said.
test('a 403 from a signed-in session is the server\'s sentence, and nobody is signed out', async () => {
  const { write, jar, cloud, views } = await app();
  jar.answer = async (_url, opts) => (opts.method ? json(403, { detail: 'CSRF check Failed' }) : json(200, []));
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: 'CSRF check Failed' });
  assert.equal(cloud.admitted(), true);
  assert.equal(views.length, 0);
});

test('a 403 because the session ended is the sign-in page, as a 401 is', async () => {
  const { write, jar, cloud, views } = await app();
  jar.answer = async (url) => (url.endsWith('/csrf/') ? json(200, {}) : json(403, { detail: 'Authentication credentials were not provided.' }));
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: SIGN_IN_FIRST });
  assert.equal(cloud.admitted(), false);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}/login`]);
});

test('offline: the sentence the cloud list uses, and nothing half-happens', async () => {
  const { write, channels, page, jar, calls } = await app();
  jar.answer = async () => { throw new Error('net::ERR_INTERNET_DISCONNECTED'); };
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: UNREACHABLE });
  assert.deepEqual(calls(), ['GET /api/devtools/csrf/'], 'the change itself was never sent');
  assert.equal((await channels['cloud-projects'](page)).error, UNREACHABLE);
  // No CSRF token to send it with: not sent either.
  jar.answer = async () => json(200, {});
  jar.cookies = [];
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: UNREACHABLE });
  assert.equal(calls().some((c) => c.startsWith('DELETE')), false);
});

test('not signed in: refused before anything is asked of the server', async () => {
  const { write, fetched, jar } = await app({ admitted: false });
  jar.answer = async () => json(200, {});
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: SIGN_IN_FIRST });
  assert.deepEqual(fetched, []);
});

test('the session ended while the app was open: the refusal, and the sign-in page comes up', async () => {
  const { write, jar, cloud, views } = await app();
  jar.answer = async (url) => (url.endsWith('/csrf/') ? json(200, {}) : json(401, { detail: 'Unauthorized' }));
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: SIGN_IN_FIRST });
  assert.equal(cloud.admitted(), false);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}/login`]);
});

test('a server that is not https is never written to', async () => {
  const { write, fetched } = await app({ apiUrl: 'http://uat.varic.ai', admitted: false });
  assert.deepEqual(await write({ action: 'delete', id: 3 }), { ok: false, error: NOT_HTTPS });
  assert.deepEqual(fetched, []);
});

test('only the main window\'s own page may ask: not the cloud view, not a child, not nobody', async () => {
  const { channels, cloud, views, fetched } = await app();
  cloud.open('/devtools?project_id=3');
  fetched.length = 0;
  for (const who of [{ sender: views[0].webContents }, { sender: {} }, {}, undefined]) {
    assert.deepEqual(await channels[CHANNEL](who, { action: 'delete', id: 3 }), { ok: false, error: 'Not allowed.' });
  }
  assert.deepEqual(fetched, []);
});

test('Electron-free', () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/cloudwrite'), 'utf8')));
});
