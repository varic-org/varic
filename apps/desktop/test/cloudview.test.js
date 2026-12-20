// The team page: the hosted server's own web UI, laid over the main window's page. It is a
// REMOTE SITE inside the app, so what is pinned here is what keeps it one — its own cookie
// jar, no bridge — and that the local page can ask for a PATH only. Its one way back to this
// computer's page is /this-computer. Where the view may go is cloudview_lock.test.js; the
// team sign-in is cloudgate.test.js.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const { errorPageUrl, PARTITION, CHANNELS, NOT_HTTPS } = require('../lib/cloudview');
const { HOSTED, LOCAL, PAGE, fakeWin, rig, event, changes, tick, inSight } = require('./cloudview_kit');

const APP_ROOT = path.join(__dirname, '..');

// ── one window ───────────────────────────────────────────────────────────────

test('two channels, and nothing is built until a page is asked for', async () => {
  const { channels, views } = await rig();
  assert.deepEqual(Object.keys(channels).sort(), ['cloud-sign-out', 'open-cloud']);
  assert.deepEqual(CHANNELS, { open: 'open-cloud', signOut: 'cloud-sign-out' });
  assert.equal(views.length, 0);
});

test('openCloud lays ONE view over the window\'s own page, at the hosted path, and builds no window', async () => {
  const { ctx, channels, views, cloud, page } = await rig({ BrowserWindow: class { constructor() { throw new Error('a second window'); } } });
  assert.deepEqual(await channels['open-cloud'](page, { path: PAGE }), { ok: true });
  assert.equal(views.length, 1);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.deepEqual(views[0].bounds, { x: 0, y: 0, width: 1200, height: 772 });
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`]);
  assert.equal(views[0].webContents.focused, 1, 'the keyboard goes to the page in front');
  assert.deepEqual(ctx.win.webContents.loaded, [], 'the local page keeps running underneath, untouched');
  assert.equal(cloud.contents(), views[0].webContents);
  // A second project: the same view, not another one.
  assert.deepEqual(await channels['open-cloud'](page, { path: '/devtools?project_id=4' }), { ok: true });
  assert.equal(views.length, 1);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.deepEqual(views[0].webContents.loaded.slice(1), [`${HOSTED}/devtools?project_id=4`]);
});

test('the view follows the window\'s size', async () => {
  const { ctx, cloud, views } = await rig();
  cloud.open(PAGE);
  ctx.win.getContentSize = () => [800, 600];
  ctx.win.handlers.resize();
  assert.deepEqual(views[0].bounds, { x: 0, y: 0, width: 800, height: 600 });
});

test('the view is a remote site: own persistent partition, sandboxed, marker-only preload', async () => {
  const { cloud, views } = await rig();
  cloud.open(PAGE);
  const { webPreferences } = views[0].options;
  assert.equal(PARTITION, 'persist:varic-cloud');
  assert.deepEqual(webPreferences, {
    partition: 'persist:varic-cloud',
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
    webviewTag: false,
    backgroundThrottling: false,
    preload: path.join(APP_ROOT, 'lib', 'cloud-preload.js'),
  });
  // NOT the app's preload.js: that one puts window.varic in the page. test/cloud_preload.test.js
  // pins what this one exposes. And it must EXIST — Electron loads the page without a word
  // when a preload path is wrong (lib/window.js holds the story).
  assert.notEqual(webPreferences.preload, path.join(APP_ROOT, 'preload.js'));
  assert.equal(fs.existsSync(webPreferences.preload), true);
});

test('the partition\'s handlers are set once: its session outlives the view', async () => {
  const { ctx, cloud, jar, views } = await rig();
  cloud.open(PAGE);
  ctx.win.handlers.closed();
  assert.equal(views[0].webContents.closed, 1, 'the view goes with its window');
  assert.equal(cloud.contents(), null);
  ctx.win = fakeWin();
  cloud.open(PAGE);
  assert.equal(views.length, 2);
  assert.equal(jar.secured, 1);
});

// ── what the local page may ask for ──────────────────────────────────────────

test('a path that is refused loads nothing, and says so', async () => {
  const { ctx, channels, views, page } = await rig();
  for (const bad of ['https://evil.com/', '//evil.com', '/\\evil.com', '', undefined]) {
    const res = await channels['open-cloud'](page, { path: bad });
    assert.equal(res.ok, false, String(bad));
    assert.match(res.error, /not a page on your Varic server/);
  }
  assert.equal((await channels['open-cloud'](page)).ok, false);
  assert.equal(views.length, 0);
  assert.deepEqual(ctx.win.children, []);
});

test('whatever the path, the address loaded is on the hosted origin', async () => {
  const { cloud, views } = await rig();
  for (const raw of ['/devtools?project_id=3', '/@evil.com', '/login?next=%2F%2Fevil.com', '/a/../../x']) {
    assert.equal(cloud.open(raw).ok, true, raw);
    assert.equal(new URL(views[0].webContents.loaded.at(-1)).origin, HOSTED, raw);
  }
});

test('only the main window\'s own page is answered: not the cloud view, not a child window', async () => {
  const { channels, views, cloud, fetched } = await rig();
  cloud.open(PAGE);
  const hosted = { sender: views[0].webContents };
  for (const who of [hosted, { sender: {} }, {}, undefined]) {
    assert.deepEqual(await channels['open-cloud'](who, { path: '/devtools?project_id=9' }), { ok: false, error: 'Not allowed.' });
  }
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`]);
  assert.deepEqual(fetched, []);
});

test('a server that is not https is refused: no view, no request, and a sentence', async () => {
  for (const apiUrl of ['http://uat.varic.ai', 'ftp://uat.varic.ai', '', undefined, 'https://user:pw@uat.varic.ai']) {
    const { channels, views, fetched, page } = await rig({ apiUrl });
    assert.deepEqual(await channels['open-cloud'](page, { path: PAGE }), { ok: false, error: NOT_HTTPS });
    assert.equal(views.length, 0);
    assert.deepEqual(fetched, []);
  }
  assert.equal(NOT_HTTPS, 'Team workspaces need a Varic server reached over https.');
});



const DOOR = `${HOSTED}/this-computer`;

test('the door home is stopped before it loads, and this computer\'s page is in front', async () => {
  for (const name of ['will-navigate', 'will-redirect']) {
    const { ctx, cloud, views, sent } = await rig();
    cloud.open(PAGE);
    const e = event();
    views[0].webContents.handlers[name](e, DOOR, false, true);
    assert.equal(e.prevented, true, name);
    assert.deepEqual(inSight(ctx.win), [], name);
    assert.equal(cloud.contents(), null);
    assert.equal(changes(sent), 1, 'the local page is told to ask again');
    assert.equal(ctx.win.webContents.focused, 1);
    // Kept, hidden, for the next team page (cloudview_reuse.test.js).
    await tick();
    assert.equal(views[0].visible, false);
    assert.equal(views[0].webContents.closed, 0);
    assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`]);
    assert.deepEqual(ctx.win.webContents.loaded, [], 'the local page is not reloaded');
  }
});

test('the door home from a team sign-in begun on New workspace lands on Home, not that stale page', async () => {
  for (const name of ['will-navigate', 'did-navigate']) {
    const { ctx, cloud, views } = await rig({ win: fakeWin(`${LOCAL}/workspaces/new?kind=team`) });
    cloud.open(PAGE);
    views[0].webContents.handlers[name](event(), DOOR, false, true);
    assert.deepEqual(ctx.win.webContents.loaded, [`${LOCAL}/devtools`], name);
  }
});

test('the door taken by the hosted page itself (pushState) is answered the moment it is seen', async () => {
  for (const [name, args] of [['did-navigate-in-page', [DOOR, true]], ['did-navigate', [`${DOOR}?x=1`]]]) {
    const { ctx, cloud, views, sent } = await rig();
    cloud.open(PAGE);
    views[0].webContents.handlers[name]({}, ...args);
    assert.deepEqual(inSight(ctx.win), [], name);
    assert.equal(changes(sent), 1, name);
  }
});

// Every hosted page is the team workspace's: its project list, agents, settings, the lot.
test('anywhere else on the hosted server, the view stays', async () => {
  const pages = ['/devtools/projects', '/devtools', '/devtools?tab=agents', '/devtools?tab=settings&section=providers', '/devtools?tab=runner', '/settings'];
  for (const page of pages) {
    const { ctx, cloud, views, sent } = await rig();
    cloud.open(PAGE);
    const wc = views[0].webContents;
    const e = event();
    wc.handlers['will-navigate'](e, `${HOSTED}${page}`);
    wc.handlers['did-navigate']({}, `${HOSTED}${page}`);
    wc.handlers['did-navigate-in-page']({}, `${HOSTED}${page}`, true);
    assert.equal(e.prevented, false, page);
    assert.deepEqual(ctx.win.children, [views[0]], page);
    assert.equal(changes(sent), 0, page);
  }
});

// ONE view per window, kept: the next page opens in it (in place where it can be:
// cloudview_reuse.test.js, which also has the see-through wizard's exception).
test('a page opened after the view was taken away opens in the same view', async () => {
  const { ctx, cloud, views } = await rig();
  cloud.open(PAGE);
  views[0].webContents.handlers['did-navigate-in-page']({}, DOOR, true);
  cloud.open('/devtools?project_id=4');
  await tick();
  assert.equal(views.length, 1);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.equal(views[0].webContents.closed, 0);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`, `${HOSTED}/devtools?project_id=4`]);
  assert.equal(cloud.contents(), views[0].webContents);
});

test('asking for the door itself shows nothing', async () => {
  const { ctx, cloud, views, sent } = await rig();
  assert.deepEqual(cloud.open('/this-computer'), { ok: true });
  assert.equal(views.length, 0);
  assert.deepEqual(ctx.win.children, []);
  assert.equal(changes(sent), 1);
});

// ── a server that does not answer ────────────────────────────────────────────

test('a hosted page that fails to load becomes a page of the app\'s own, with two ways out', async () => {
  const { cloud, views } = await rig();
  cloud.open(PAGE);
  const wc = views[0].webContents;
  wc.handlers['did-fail-load']({}, -102, 'ERR_CONNECTION_REFUSED', `${HOSTED}${PAGE}`, true);
  const shown = wc.loaded.at(-1);
  assert.ok(shown.startsWith('data:text/html'));
  const html = decodeURIComponent(shown.slice(shown.indexOf(',') + 1));
  assert.match(html, /Can’t reach your Varic server/);
  // The ways out are links the view's own lock already understands: no channel of its own.
  assert.match(html, /id="retry" href="https:\/\/uat\.varic\.ai\/devtools\?project_id=3"/);
  assert.match(html, /id="back" href="https:\/\/uat\.varic\.ai\/this-computer"/);
  assert.ok(!/<script/i.test(html));
});

test('the failure page: a frame, a replaced navigation, and its own failure are not failures', async () => {
  const { cloud, views } = await rig();
  cloud.open(PAGE);
  const wc = views[0].webContents;
  wc.handlers['did-fail-load']({}, -102, 'x', 'https://ads.example/frame', false);
  wc.handlers['did-fail-load']({}, -3, 'ERR_ABORTED', `${HOSTED}${PAGE}`, true);
  wc.handlers['did-fail-load']({}, -300, 'x', 'data:text/html,x', true);
  assert.deepEqual(wc.loaded, [`${HOSTED}${PAGE}`]);
});

test('the failure page never links off the hosted server, and escapes what it prints', async () => {
  const html = (url) => { const u = errorPageUrl(HOSTED, url); return decodeURIComponent(u.slice(u.indexOf(',') + 1)); };
  assert.match(html('https://evil.com/x'), /id="retry" href="https:\/\/uat\.varic\.ai\/"/);
  assert.match(html('javascript:alert(1)'), /id="retry" href="https:\/\/uat\.varic\.ai\/"/);
  const odd = html(`${HOSTED}/devtools?x="><script>alert(1)</script>`);
  assert.ok(!odd.includes('<script>'));
});

// ── the module ───────────────────────────────────────────────────────────────

test('Electron-free, and never the app\'s own preload', async () => {
  const src = fs.readFileSync(require.resolve('../lib/cloudview'), 'utf8');
  assert.ok(!/require\('electron'\)/.test(src));
  assert.ok(!/BrowserWindow\(/.test(src), 'no window of its own');
  assert.ok(!src.includes("'preload.js'"));
});

// A drag region is the WINDOW's: the local page's header would swallow real clicks on the view
// laid over it (seen in the real window: the sign-in's email field could not be clicked).
test('while the view is up the page underneath drags nothing, and drags again once it is gone', async () => {
  const { ctx, channels, cloud, page } = await rig();
  const local = ctx.win.webContents;
  const css = []; const removed = []; const on = {};
  local.insertCSS = async (text) => { css.push(text); return `key${css.length}`; };
  local.removeInsertedCSS = async (key) => { removed.push(key); };
  local.on = (event, fn) => { on[event] = fn; };
  local.removeListener = (event) => { delete on[event]; };
  await channels['open-cloud'](page, { path: PAGE });
  assert.equal(css.length, 1);
  assert.match(css[0], /-webkit-app-region:\s*no-drag\s*!important/);
  on['did-finish-load'](); // the local page reloads underneath: told again
  assert.equal(css.length, 2);
  cloud.dismiss();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(removed, ['key2']);
  assert.equal(on['did-finish-load'], undefined);
});
