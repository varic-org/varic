// The cloud view: the hosted server's own web UI, laid over the main window's page. It is a
// REMOTE SITE inside the app, so what is pinned here is what keeps it one — its own cookie
// jar, no bridge — and what keeps the app ONE window with ONE project list: the hosted list
// is never shown, and the local page can ask for a PATH only. Where the view may go is
// cloudview_lock.test.js; the sign-in gate is cloudgate.test.js.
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

test('five channels, and signed in nothing is built until a page is asked for', async () => {
  const { channels, views } = await rig();
  assert.deepEqual(Object.keys(channels).sort(), ['cloud-account', 'cloud-projects', 'cloud-read', 'cloud-sign-out', 'open-cloud']);
  assert.deepEqual(CHANNELS, { projects: 'cloud-projects', read: 'cloud-read', open: 'open-cloud', account: 'cloud-account', signOut: 'cloud-sign-out' });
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
    assert.deepEqual(await channels['cloud-projects'](who), { signedIn: false, projects: [] });
  }
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`]);
  assert.deepEqual(fetched, []);
});

test('a server that is not https is refused: no view, no request, and a sentence', async () => {
  for (const apiUrl of ['http://uat.varic.ai', 'ftp://uat.varic.ai', '', undefined, 'https://user:pw@uat.varic.ai']) {
    const { channels, views, fetched, page } = await rig({ apiUrl });
    assert.deepEqual(await channels['open-cloud'](page, { path: PAGE }), { ok: false, error: NOT_HTTPS });
    assert.deepEqual(await channels['cloud-projects'](page), { signedIn: false, projects: [], error: NOT_HTTPS });
    assert.equal(views.length, 0);
    assert.deepEqual(fetched, []);
  }
  assert.equal(NOT_HTTPS, 'Cloud projects need a Varic server reached over https.');
});



test('a full navigation to the hosted list is stopped before it starts, and the view is taken away', async () => {
  for (const name of ['will-navigate', 'will-redirect']) {
    const { ctx, cloud, views, sent } = await rig();
    cloud.open(PAGE);
    const e = event();
    views[0].webContents.handlers[name](e, `${HOSTED}/devtools/projects`, false, true);
    assert.equal(e.prevented, true, name);
    assert.deepEqual(inSight(ctx.win), [], name);
    assert.equal(cloud.contents(), null);
    assert.equal(changes(sent), 1, 'the local page is told to ask again');
    assert.equal(ctx.win.webContents.focused, 1);
    // Kept, hidden, for the next hosted page (cloudview_reuse.test.js).
    await tick();
    assert.equal(views[0].visible, false);
    assert.equal(views[0].webContents.closed, 0);
    assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`]);
    assert.deepEqual(ctx.win.webContents.loaded, [], 'the local page is already on its list: it is not reloaded');
  }
});

test('a navigation the hosted page makes itself (pushState) is answered the moment it is seen', async () => {
  for (const [name, args] of [
    ['did-start-navigation', [`${HOSTED}/devtools/projects`, true, true]],
    ['did-navigate-in-page', [`${HOSTED}/devtools/projects`, true]],
    ['did-navigate', [`${HOSTED}/devtools/projects?github=connected`]],
  ]) {
    const { ctx, cloud, views, sent } = await rig();
    cloud.open(PAGE);
    views[0].webContents.handlers[name]({}, ...args);
    assert.deepEqual(inSight(ctx.win), [], name);
    assert.equal(changes(sent), 1, name);
  }
});

test('anywhere else on the hosted server, the view stays', async () => {
  const { ctx, cloud, views, sent } = await rig();
  cloud.open(PAGE);
  const wc = views[0].webContents;
  wc.handlers['did-navigate']({}, `${HOSTED}/devtools?project_id=3&tab=chat`);
  wc.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects?new=1`, true);
  wc.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, false); // a frame's own business
  wc.handlers['did-start-navigation']({}, `${HOSTED}/settings`, true, true);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.equal(changes(sent), 0);
});

// The local page is the app: it ROUTES there in place. Loading it again is the whole window
// going blank and drawing again (the owner's "the full app is refreshing" on Skills → Agents).
const routedTo = (wc) => wc.ran.map((code) => (code.match(/history\.pushState\(null, '', (".*?")\)/) || [])[1]).filter(Boolean).map((j) => JSON.parse(j));

test('taken away while the local page is somewhere else: the local page goes to its list, in place', async () => {
  const { ctx, cloud, views } = await rig({ win: fakeWin(`${LOCAL}/devtools?project_id=1`) });
  cloud.open(PAGE);
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, true);
  assert.deepEqual(ctx.win.webContents.loaded, [], 'not loaded again');
  assert.deepEqual(routedTo(ctx.win.webContents), ['/devtools/projects']);
});

test('the view stays over the local page until the local page has drawn where it went', async () => {
  const { ctx, cloud, views, sent } = await rig({ win: fakeWin(`${LOCAL}/devtools?tab=skills`) });
  let drawn;
  ctx.win.webContents.answer = () => new Promise((resolve) => { drawn = resolve; });
  cloud.open('/devtools?tab=skills');
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools?tab=agents`, true);
  assert.equal(cloud.contents(), null, 'the app menu acts on the local page at once');
  assert.equal(changes(sent), 1);
  await tick();
  assert.deepEqual(ctx.win.children, [views[0]], 'still covering: the local page is still on Skills');
  drawn();
  await tick();
  assert.deepEqual(inSight(ctx.win), []);
  assert.equal(views[0].visible, false);
  assert.equal(views[0].webContents.closed, 0, 'kept for the next hosted page');
  assert.deepEqual(ctx.win.webContents.loaded, []);
});

test('a local page that cannot be routed in place is loaded there instead', async () => {
  const { ctx, cloud, views } = await rig({ win: fakeWin(`${LOCAL}/devtools?tab=skills`) });
  ctx.win.webContents.answer = () => Promise.reject(new Error('the page is gone'));
  cloud.open('/devtools?tab=skills');
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools?tab=agents`, true);
  await tick();
  assert.deepEqual(ctx.win.webContents.loaded, [`${LOCAL}/devtools?tab=agents`]);
  assert.deepEqual(inSight(ctx.win), []);
});

// From a cloud project, the workspace's pages are the CLOUD workspace's — its Skills,
// Integrations, Models, Boxes, a team agent, the team harness. The local page cannot show them,
// so the view keeps them. The project list and the mixed lists (below) are the app's own.
test('from a cloud project, every workspace page stays in the view: it is the cloud workspace\'s', async () => {
  const pages = [
    '/devtools', // ‹ Workspace, the workspace home
    '/devtools?tab=agents&agent=3', '/devtools?tab=agents&new=team', '/devtools?tab=skills',
    '/devtools?tab=integrations&section=github', '/devtools?tab=models', '/devtools?tab=runner',
    '/devtools?tab=settings&section=providers&add=team', '/devtools?tab=settings&section=intelligence', '/settings',
  ];
  for (const page of pages) {
    for (const name of ['did-navigate-in-page', 'did-start-navigation', 'did-navigate']) {
      const { ctx, cloud, views, sent } = await rig({ win: fakeWin(`${LOCAL}/devtools?project_id=1`) });
      cloud.open(PAGE);
      views[0].webContents.handlers[name]({}, `${HOSTED}${page}`, true, true);
      assert.deepEqual(ctx.win.children, [views[0]], `${name} ${page}`);
      assert.deepEqual(ctx.win.webContents.loaded, [], `${name} ${page}: the local page is not touched`);
      assert.equal(changes(sent), 0, `${name} ${page}`);
    }
    const { ctx, cloud, views } = await rig();
    cloud.open(PAGE);
    const e = event();
    views[0].webContents.handlers['will-navigate'](e, `${HOSTED}${page}`);
    assert.equal(e.prevented, false, page);
    assert.deepEqual(ctx.win.children, [views[0]], page);
  }
});

test('the local page can open the cloud workspace\'s own pages in the view', async () => {
  const { ctx, cloud, views } = await rig();
  assert.deepEqual(cloud.open('/devtools?tab=integrations'), { ok: true });
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}/devtools?tab=integrations`]);
});

test('the hosted Agents list and AI providers hand back to the local page, which lists both groups', async () => {
  for (const page of ['/devtools?tab=agents', '/devtools?tab=settings&section=providers']) {
    const { ctx, cloud, views, sent } = await rig({ win: fakeWin(`${LOCAL}/devtools?project_id=1`) });
    cloud.open('/devtools?tab=agents&agent=3');
    views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}${page}`, true);
    await tick();
    assert.deepEqual(inSight(ctx.win), [], page);
    assert.deepEqual(ctx.win.webContents.loaded, [], page);
    assert.deepEqual(routedTo(ctx.win.webContents), [page], page);
    assert.equal(changes(sent), 1, page);
  }
});

test('from the cloud workspace, Projects hands back to the ONE list on the local page', async () => {
  const { ctx, cloud, views } = await rig({ win: fakeWin(`${LOCAL}/devtools?project_id=1`) });
  cloud.open('/devtools?tab=skills');
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, true);
  await tick();
  assert.deepEqual(inSight(ctx.win), []);
  assert.deepEqual(routedTo(ctx.win.webContents), ['/devtools/projects']);
});

// ONE view per window, kept: the next page opens in it (in place where it can be:
// cloudview_reuse.test.js, which also has the see-through wizard's exception).
test('a page opened after the view was taken away opens in the same view', async () => {
  const { ctx, cloud, views } = await rig();
  cloud.open(PAGE);
  views[0].webContents.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools/projects`, true);
  cloud.open('/devtools?project_id=4');
  await tick();
  assert.equal(views.length, 1);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.equal(views[0].webContents.closed, 0);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`, `${HOSTED}/devtools?project_id=4`]);
  assert.equal(cloud.contents(), views[0].webContents);
});

test('asking for the hosted list itself shows nothing', async () => {
  const { ctx, cloud, views, sent } = await rig();
  assert.deepEqual(cloud.open('/devtools/projects'), { ok: true });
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
  assert.match(html, /id="back" href="https:\/\/uat\.varic\.ai\/devtools\/projects"/);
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
