// SIGN IN TO VARIC FIRST (lib/cloudgate.js, lib/cloudview.js). Only a user signed in to the
// hosted server uses the app: until the server says so the window is the hosted sign-in and
// nothing else — the local page is not loaded, nothing it or a deep link asks for is done,
// and the only way out is the SHELL asking the server. Log out and a session that ends while
// the app is open both come back here.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const cloudgate = require('../lib/cloudgate');
const { NOT_HTTPS } = require('../lib/cloudview');
const { HOSTED, PAGE, json, rig, event, changes, tick, inSight, fakeWin } = require('./cloudview_kit');

const LOGIN = `${HOSTED}/login`;
const SIGN_IN_FIRST = { ok: false, error: 'Sign in to Varic first.' };
const refused = async () => { throw new Error('net::ERR_CONNECTION_REFUSED'); };
const signedOut = async () => json(401, { detail: 'Unauthorized' });
const html = (url) => decodeURIComponent(url.slice(url.indexOf(',') + 1));
// A rig that has not been let in, with the server answering `answer` and the flag as `ever`.
async function launch(answer, { ever = false, ...over } = {}) {
  const r = await rig({ admitted: false, ...over });
  r.jar.answer = answer;
  if (ever) cloudgate.remember(r.ctx.appDir, true);
  await r.cloud.enter();
  return r;
}
const gated = () => launch(signedOut);
// The hosted server once the user has signed in: /me/ says who, the rest is empty.
const signedIn = async (url) => json(200, url.endsWith('/me/') ? { id: 7, username: 'ada@example.com', email: 'ada@example.com' } : []);

// ── the decision ─────────────────────────────────────────────────────────────

test('what the window shows first: the whole table', () => {
  const table = [
    // origin, the server's answer, signed in before → verdict
    [HOSTED, 'in', false, 'enter'],
    [HOSTED, 'in', true, 'enter'],
    [HOSTED, 'out', false, 'sign-in'],
    [HOSTED, 'out', true, 'sign-in'], // the server said no: having been signed in once changes nothing
    [HOSTED, 'unreachable', true, 'enter'],
    [HOSTED, 'unreachable', false, 'unreachable'],
    [null, 'in', true, 'refused'],
    [null, 'unreachable', false, 'refused'],
  ];
  for (const [origin, state, ever, verdict] of table) {
    assert.equal(cloudgate.atLaunch({ origin, state, ever }), verdict, `${origin} ${state} ${ever}`);
  }
});

test('signed in: the local page, and no view', async () => {
  const { views, local, fetched, ctx, cloud } = await launch(signedIn);
  assert.equal(fetched[0][0], `${HOSTED}/api/devtools/me/`);
  assert.equal(fetched[0][1].credentials, 'include');
  assert.equal(fetched[0][1].redirect, 'error');
  assert.equal(local.length, 1);
  assert.equal(views.length, 0);
  assert.equal(cloud.admitted(), true);
  assert.equal(cloudgate.everSignedIn(ctx.appDir), true);
});

test('not signed in (401, 403): the hosted /login over the whole window, and the local page is not loaded', async () => {
  for (const status of [401, 403]) {
    const { views, local, ctx, cloud } = await launch(async () => json(status, {}));
    assert.deepEqual(local, [], 'the local page is not asked for');
    assert.deepEqual(ctx.win.webContents.loaded, [], 'and nothing is loaded in its place by the gate');
    assert.deepEqual(views[0].webContents.loaded, [LOGIN]);
    assert.deepEqual(ctx.win.children, [views[0]]);
    assert.deepEqual(views[0].bounds, { x: 0, y: 0, width: 1200, height: 772 });
    assert.equal(cloud.admitted(), false);
    assert.equal(cloud.contents(), views[0].webContents, 'the menu acts on the sign-in page');
    await tick();
    assert.equal(views[0].webContents.cleared, 1, 'Back has nowhere to go');
  }
});

test('unreachable, signed in before: the app, and nothing is forgotten', async () => {
  const { views, local, ctx } = await launch(refused, { ever: true });
  assert.equal(local.length, 1);
  assert.equal(views.length, 0);
  assert.equal(cloudgate.everSignedIn(ctx.appDir), true);
});

test('unreachable, never signed in: "Can\'t reach your Varic server" with Retry, and no way in', async () => {
  for (const answer of [refused, async () => json(502, {}), async () => ({ status: 200, ok: true, json: async () => { throw new Error('html'); } })]) {
    const { views, local, cloud } = await launch(answer);
    assert.deepEqual(local, []);
    const page = html(views[0].webContents.loaded[0]);
    assert.match(page, /Can’t reach your Varic server/);
    assert.match(page, /id="retry" href="https:\/\/uat\.varic\.ai\/login"/);
    assert.ok(!page.includes('id="back"'), 'there is nothing to go back to');
    assert.ok(!/not affected/.test(page));
    assert.equal(cloud.admitted(), false);
  }
});

test('a server that is not https: the refusal sentence is the page, and nothing is asked', async () => {
  for (const apiUrl of ['http://uat.varic.ai', '', 'https://user:pw@uat.varic.ai']) {
    const { views, local, sentences, fetched, cloud } = await launch(signedIn, { apiUrl, ever: true });
    assert.deepEqual(sentences, [NOT_HTTPS]);
    assert.deepEqual(local, []);
    assert.deepEqual(fetched, []);
    assert.equal(views.length, 0);
    assert.equal(cloud.admitted(), false);
  }
});

test('the flag is one boolean in the app data dir, and carries nothing else', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cloudgate-test-'));
  assert.equal(cloudgate.everSignedIn(dir), false);
  cloudgate.remember(dir, true);
  assert.equal(fs.readFileSync(path.join(dir, cloudgate.FLAG_FILE), 'utf8'), '{"signedIn":true}\n');
  assert.equal(cloudgate.everSignedIn(dir), true);
  cloudgate.remember(dir, false);
  assert.equal(fs.existsSync(path.join(dir, cloudgate.FLAG_FILE)), false);
  cloudgate.remember(dir, false); // already gone
  fs.writeFileSync(path.join(dir, cloudgate.FLAG_FILE), 'not json');
  assert.equal(cloudgate.everSignedIn(dir), false);
  fs.writeFileSync(path.join(dir, cloudgate.FLAG_FILE), '{"signedIn":"yes"}');
  assert.equal(cloudgate.everSignedIn(dir), false);
});

// ── nothing behind the gate ──────────────────────────────────────────────────

test('at the gate the local page gets nothing: no project, no view, no account, no dismissal', async () => {
  const { channels, page, cloud, views, fetched, ctx } = await gated();
  const before = fetched.length;
  assert.deepEqual(await channels['open-cloud'](page, { path: PAGE }), SIGN_IN_FIRST);
  assert.deepEqual(await channels['cloud-projects'](page), { signedIn: false, projects: [] });
  assert.equal(await channels['cloud-account'](page), null);
  assert.equal(cloud.dismiss(), false);
  assert.deepEqual(ctx.win.children, [views[0]], 'the gate is still up');
  assert.deepEqual(views[0].webContents.loaded, [LOGIN]);
  assert.equal(fetched.length, before, 'and the server is not asked on its behalf');
});

test('a deep link at the gate is not taken, so the caller holds it; signed in, it is', async () => {
  const { cloud, views, jar } = await gated();
  assert.equal(cloud.route('/devtools?project_id=3'), false);
  assert.deepEqual(views[0].webContents.loaded, [LOGIN]);
  jar.answer = signedIn;
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, true);
  await tick();
  assert.equal(cloud.route('/devtools?project_id=3'), true);
  assert.equal(views.at(-1).webContents.loaded.at(-1), `${HOSTED}/devtools?project_id=3`);
});

test('main.js holds every deep link until the gate is passed', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  const navigate = src.slice(src.indexOf('navigate: (dest) => {'), src.indexOf('showWindow: () => showWindow()'));
  assert.match(navigate, /^navigate: \(dest\) => \{\n\s+if \(!cloud\.admitted\(\)\) return false;/);
  // The window's page is the gate's decision; main.js loads the local page nowhere else.
  assert.equal((src.match(/backend\.loadUi\(ctx\)/g) || []).length, 1);
  assert.match(src, /showLocal: \(\) => booted\.then\(\(\) => backend\.loadUi\(ctx\)\)/);
});

// ── the way out is the server's word ─────────────────────────────────────────

test('sign-in ends on the hosted list: the view goes, the local page loads, the page is told', async () => {
  const { views, local, sent, ctx, cloud, jar } = await gated();
  const wc = views[0].webContents;
  wc.handlers['did-navigate']({}, LOGIN);
  await tick();
  assert.equal(cloud.admitted(), false);
  jar.answer = signedIn;
  wc.url = `${HOSTED}/devtools/projects`;
  wc.handlers['did-navigate-in-page']({}, wc.url, true);
  assert.equal(views[0].visible, false, 'the hosted list is not shown while the server is asked');
  await tick();
  assert.equal(cloud.admitted(), true);
  assert.deepEqual(inSight(ctx.win), []);
  assert.equal(local.length, 1);
  assert.equal(changes(sent), 1);
  assert.equal(cloudgate.everSignedIn(ctx.appDir), true);
});

test('sign-in on the way to somewhere (`next`): the view stays there and the local page loads behind it', async () => {
  const { views, local, ctx, cloud, jar } = await gated();
  const wc = views[0].webContents;
  jar.answer = signedIn;
  wc.url = `${HOSTED}${PAGE}`;
  wc.handlers['did-navigate-in-page']({}, wc.url, true);
  await tick();
  assert.equal(cloud.admitted(), true);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.equal(local.length, 1);
});

test('leaving the sign-in page without signing in opens nothing', async () => {
  const { views, local, cloud } = await gated();
  const wc = views[0].webContents;
  for (const to of ['/signup', '/verify-email', '/invite/abc', '/open?project_id=3', '/settings']) {
    wc.url = `${HOSTED}${to}`;
    wc.handlers['did-navigate-in-page']({}, wc.url, true);
    await tick();
    assert.equal(cloud.admitted(), false, to);
    assert.deepEqual(wc.loaded, [LOGIN], `${to}: sign-up and the rest work inside the gate`);
  }
  assert.deepEqual(local, []);
});

test('heading for the hosted list without signing in is the sign-in page again', async () => {
  const { views, local, cloud } = await gated();
  const wc = views[0].webContents;
  const e = event();
  wc.handlers['will-navigate'](e, `${HOSTED}/devtools/projects`);
  assert.equal(e.prevented, true);
  await tick();
  assert.equal(cloud.admitted(), false);
  assert.deepEqual(wc.loaded, [LOGIN, LOGIN]);
  assert.equal(views[0].visible, true);
  assert.deepEqual(local, []);
});

test('Retry on the unreachable page lets a signed-in profile in once the server answers', async () => {
  const { views, local, cloud, jar } = await launch(refused);
  const wc = views[0].webContents;
  jar.answer = signedIn;
  wc.url = LOGIN;
  wc.handlers['did-navigate']({}, LOGIN);
  await tick();
  assert.equal(cloud.admitted(), true);
  assert.equal(local.length, 1);
});

test('a page that fails to load at the gate has Retry and no way back', async () => {
  const { views } = await gated();
  const wc = views[0].webContents;
  wc.handlers['did-fail-load']({}, -102, 'ERR_CONNECTION_REFUSED', `${HOSTED}/signup`, true);
  const page = html(wc.loaded.at(-1));
  assert.match(page, /id="retry" href="https:\/\/uat\.varic\.ai\/signup"/);
  assert.ok(!page.includes('id="back"'));
});

// ── back to the gate ─────────────────────────────────────────────────────────

test('the session ended while the app was open: the next cloudProjects 401 is the gate', async () => {
  const { channels, page, views, ctx, cloud, jar, local } = await rig();
  assert.equal(cloudgate.everSignedIn(ctx.appDir), true);
  jar.answer = signedOut;
  assert.deepEqual(await channels['cloud-projects'](page), { signedIn: false, projects: [] });
  assert.equal(cloud.admitted(), false);
  assert.deepEqual(views[0].webContents.loaded, [LOGIN]);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.equal(ctx.win.webContents.loaded.length, 1, 'the local page is unloaded, not covered');
  assert.ok(ctx.win.webContents.loaded[0].startsWith('data:text/html'));
  assert.equal(cloudgate.everSignedIn(ctx.appDir), false, 'offline no longer lets this profile in');
  assert.deepEqual(local, []);
  // Nothing opens behind the gate — and the window is the shell's blank page now, which is
  // not the app's own page, so the channel does not answer it at all (lib/sender.js).
  assert.deepEqual(cloud.open(PAGE), SIGN_IN_FIRST);
  assert.deepEqual(await channels['open-cloud'](page, { path: PAGE }), { ok: false, error: 'Not allowed.' });
});

test('Log out: the server is told, the partition is emptied, and only then is the sign-in page loaded', async () => {
  const { channels, page, views, ctx, cloud, jar, fetched } = await rig();
  const order = [];
  jar.answer = async (url, opts) => { order.push(`${opts.method || 'GET'} ${new URL(url).pathname}`); return json(200, {}); };
  const res = channels['cloud-sign-out'](page);
  assert.equal(cloud.admitted(), false, 'gated before anything is awaited');
  assert.equal(views.length, 0, 'no sign-in page while the old cookie is still there');
  assert.deepEqual(await res, { ok: true });
  assert.deepEqual(order, ['GET /api/devtools/csrf/', 'POST /api/devtools/logout/']);
  const post = fetched.at(-1)[1];
  assert.equal(post.headers['X-CSRFToken'], 'CSRF');
  assert.equal(post.headers.Origin, HOSTED);
  assert.equal(jar.cleared, 1);
  assert.deepEqual(jar.cookies, []);
  assert.deepEqual(views[0].webContents.loaded, [LOGIN]);
  assert.ok(ctx.win.webContents.loaded[0].startsWith('data:text/html'));
  assert.equal(cloudgate.everSignedIn(ctx.appDir), false);
  assert.ok(!JSON.stringify(await res).includes('CSRF'));
});

test('Log out with the server unreachable still empties the partition and gates', async () => {
  const { channels, page, views, cloud, jar } = await rig();
  jar.answer = refused;
  assert.deepEqual(await channels['cloud-sign-out'](page), { ok: true });
  assert.equal(jar.cleared, 1);
  assert.equal(cloud.admitted(), false);
  assert.deepEqual(views[0].webContents.loaded, [LOGIN]);
});

test('an answer that was on its way when Log out began does not let the profile back in', async () => {
  const { channels, page, views, cloud, jar } = await gated();
  let release;
  jar.answer = (url) => (url.endsWith('/me/') ? new Promise((resolve) => { release = () => resolve(json(200, { email: 'ada@example.com' })); }) : Promise.resolve(json(200, {})));
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/settings`, true);
  const out = channels['cloud-sign-out'](page);
  release();
  await out;
  await tick();
  assert.equal(cloud.admitted(), false);
});

test('Log out on the hosted side (the view reaches /login) is the gate where it stands', async () => {
  const { views, ctx, cloud, jar } = await rig();
  cloud.open(PAGE);
  const wc = views[0].webContents;
  jar.answer = signedOut;
  wc.url = `${LOGIN}?next=%2Fdevtools%3Fproject_id%3D3&reason=expired`;
  wc.handlers['did-navigate']({}, wc.url);
  assert.equal(cloud.admitted(), false);
  assert.ok(ctx.win.webContents.loaded[0].startsWith('data:text/html'), 'the local page behind the view is unloaded');
  assert.deepEqual(wc.loaded, [`${HOSTED}${PAGE}`], 'the hosted page keeps its `next`');
  await tick();
  assert.equal(cloud.admitted(), false);
  assert.equal(cloudgate.everSignedIn(ctx.appDir), false);
});

test('only the main window\'s own page may sign out or read the account', async () => {
  const { channels, views, cloud, jar } = await rig();
  cloud.open(PAGE);
  for (const who of [{ sender: views[0].webContents }, { sender: {} }, {}, undefined]) {
    assert.deepEqual(await channels['cloud-sign-out'](who), { ok: false, error: 'Not allowed.' });
    assert.equal(await channels['cloud-account'](who), null);
  }
  assert.equal(jar.cleared, 0);
  assert.equal(cloud.admitted(), true);
});

// ── who is signed in ─────────────────────────────────────────────────────────

test('cloudAccount: the hosted email, name and current workspace, and nothing else', async () => {
  const { channels, page, jar } = await rig();
  jar.answer = async (url) => (url.endsWith('/me/')
    ? { ...json(200, { id: 7, username: 'ada', email: 'ada@example.com', is_staff: true, token: 'SECRET' }), headers: { 'set-cookie': 'sessionid=SECRET' } }
    : json(200, [{ id: 3, name: 'Old', slug: 'old', status: 'active', is_active: false }, { id: 5, name: 'Analytical Engines', slug: 'ae', status: 'active', is_active: true, secret: 'SECRET' }, { id: 9, name: 'Pending', slug: 'p', status: 'invited', is_active: false }, { id: 'x', name: 'Bad id', status: 'active' }]));
  const account = await channels['cloud-account'](page);
  // The joined workspaces too, for the header switcher: id, name, slug and which is active.
  assert.deepEqual(account, {
    email: 'ada@example.com', name: '', workspace: 'Analytical Engines',
    workspaces: [{ id: 3, name: 'Old', slug: 'old', active: false }, { id: 5, name: 'Analytical Engines', slug: 'ae', active: true }],
  });
  assert.ok(!JSON.stringify(account).includes('SECRET'));
});

// PR #931 re-review: a first-joined fallback named a workspace the server did not mark active,
// so the header and the reads (cloudread refuses with "no workspace") disagreed.
test('cloudAccount: no workspace marked active names none, not the first one joined', async () => {
  const { channels, page, jar } = await rig();
  jar.answer = async (url) => (url.endsWith('/me/')
    ? json(200, { username: 'ada', email: 'ada@example.com' })
    : json(200, [{ id: 3, name: 'Old', slug: 'old', status: 'active', is_active: false }, { id: 5, name: 'New', slug: 'new', status: 'active', is_active: false }]));
  const account = await channels['cloud-account'](page);
  assert.equal(account.workspace, '');
  assert.deepEqual(account.workspaces.map((w) => w.active), [false, false]);
});

test('cloudAccount: no workspace list is still an account; no sign-in or no server is null', async () => {
  const { channels, page, jar } = await rig();
  jar.answer = async (url) => (url.endsWith('/me/') ? json(200, { username: 'ada', email: '' }) : json(500, {}));
  assert.deepEqual(await channels['cloud-account'](page), { email: 'ada', name: '', workspace: '', workspaces: [] });
  jar.answer = refused;
  assert.equal(await channels['cloud-account'](page), null);
  jar.answer = signedOut;
  assert.equal(await channels['cloud-account'](page), null);
});

test('cloudAccount offline: the last active workspace still names the header and the landing chat', async () => {
  const { channels, page, jar, ctx } = await rig();
  cloudgate.remember(ctx.appDir, true, { id: 7, name: 'Acme' });
  jar.answer = refused;
  assert.deepEqual(await channels['cloud-account'](page), {
    email: '', name: '', workspace: 'Acme', workspaces: [{ id: 7, name: 'Acme', slug: '', active: true }],
  });
  jar.answer = signedOut; // the server said no: no workspace is kept for a sign-out
  assert.equal(await channels['cloud-account'](page), null);
});

test('Electron-free', () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/cloudgate'), 'utf8')));
});

// Offline, the team pass push still names the workspace (lib/teampass.js): the flag keeps the
// last active one. Its id and name, nothing else; a plain "signed in" keeps it.
test('the flag remembers the last active workspace, and a sign-out forgets it', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cloudgate-ws-'));
  assert.equal(cloudgate.lastWorkspace(dir), null);
  cloudgate.remember(dir, true, { id: 7, name: 'Acme', token: 'SECRET' });
  assert.deepEqual(cloudgate.lastWorkspace(dir), { id: 7, name: 'Acme' });
  assert.ok(!fs.readFileSync(path.join(dir, cloudgate.FLAG_FILE), 'utf8').includes('SECRET'));
  cloudgate.remember(dir, true);
  assert.deepEqual(cloudgate.lastWorkspace(dir), { id: 7, name: 'Acme' });
  assert.equal(cloudgate.everSignedIn(dir), true);
  cloudgate.remember(dir, false);
  assert.equal(cloudgate.lastWorkspace(dir), null);
  fs.writeFileSync(path.join(dir, cloudgate.FLAG_FILE), '{"signedIn":true,"workspace":{"id":"7","name":"x"}}');
  assert.equal(cloudgate.lastWorkspace(dir), null);
});

// lib/teampass.js hangs off these two: it refreshes when the sign-in or the view changes, and
// revokes the pass while the hosted cookie still works.
test('the team pass hooks: onChange on sign-in and gate, beforeSignOut before the cookie goes', async () => {
  const seen = [];
  const { channels, page, jar, cloud } = await rig({ hooks: { onChange: () => seen.push('change'), beforeSignOut: async () => seen.push(`revoke cleared=${jar.cleared}`) } });
  assert.ok(seen.includes('change'), 'signed in');
  seen.length = 0;
  await channels['cloud-sign-out'](page);
  assert.deepEqual(seen, ['change', 'revoke cleared=0']);
  assert.equal(cloud.admitted(), false);
});

// lib/serverchoose.js lays its "Change server" strip over the gate on this hook.
test('onGate: up once the gate page is on the view, down when the server lets the profile in', async () => {
  const seen = [];
  const win = fakeWin();
  const r = await launch(signedOut, { win, hooks: { onGate: (up) => seen.push([up, win.children.length]) } });
  assert.deepEqual(seen, [[true, 1]], 'after the view is on the window, so the strip goes above it');
  r.jar.answer = signedIn;
  r.views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, true);
  await tick();
  assert.deepEqual(seen.map(([up]) => up), [true, false]);
  await r.channels['cloud-sign-out'](r.page);
  assert.equal(seen.at(-1)[0], true);
});

// Every page put on the view at the gate says so again, after the view is on the window: a
// view added later (or re-added) would otherwise sit over the strip.
test('onGate: every page shown at the gate raises it again', async () => {
  const seen = [];
  const win = fakeWin();
  const r = await launch(signedOut, { win, hooks: { onGate: (up) => seen.push([up, win.children.length]) } });
  const before = seen.length;
  // Heading for the hosted list without signing in: the sign-in page again, shown anew.
  r.views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, true);
  await tick();
  await tick();
  assert.ok(seen.length > before, 'raised again');
  assert.deepEqual(seen.at(-1), [true, win.children.length]);
});

// Signed in, a hosted page shown over the window says so too (down): lib/serverchoose.js puts
// its version block back above a cloud view that was just (re)built.
test('onGate: a hosted page shown when signed in says so, after the view is on the window', async () => {
  const seen = [];
  const win = fakeWin();
  const r = await launch(signedIn, { win, hooks: { onGate: (up) => seen.push([up, win.children.length]) } });
  seen.length = 0;
  await r.channels['open-cloud'](r.page, { path: '/devtools?project_id=3' });
  assert.deepEqual(seen, [[false, 1]]);
});

// ── the chosen server ────────────────────────────────────────────────────────
// lib/server.js puts the chosen server's origin on ctx.apiUrl: the gate asks THAT server and
// shows ITS sign-in, never the build's default.
test('a chosen server is the one the gate asks and the one whose sign-in is shown', async () => {
  const acme = 'https://varic.acme.com';
  const { views, fetched, cloud } = await launch(signedOut, { apiUrl: acme });
  assert.ok(fetched.length > 0);
  for (const [url] of fetched) assert.ok(url.startsWith(`${acme}/`), url);
  assert.deepEqual(views[0].webContents.loaded, [`${acme}/login`]);
  assert.equal(cloud.admitted(), false);
});

test('a chosen server over plain http that is not this machine is refused, and nothing is asked', async () => {
  const { fetched, views, cloud } = await launch(signedIn, { apiUrl: 'http://varic.acme.com' });
  assert.deepEqual(fetched, []);
  assert.deepEqual(views, []);
  assert.equal(cloud.admitted(), false);
});
