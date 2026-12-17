// How the cloud view comes and goes (lib/cloudview-paint.js): never on screen before its page
// has rendered, see-through where the hosted page is, and in the local page's theme. What the
// view is and where it may go: cloudview.test.js, cloudview_lock.test.js, cloudgate.test.js.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const paint = require('../lib/cloudview-paint');
const theme = require('../lib/theme');
const { cloudPath, errorPageUrl } = require('../lib/cloudview');
const { pageUrl } = require('../lib/backend/page');
const { windowOptions } = require('../lib/window');
const { HOSTED, LOCAL, PAGE, json, rig, changes, tick, inSight } = require('./cloudview_kit');

const html = (url) => decodeURIComponent(url.slice(url.indexOf(',') + 1));
const dark = { shouldUseDarkColors: true };
const light = { shouldUseDarkColors: false };
// A page that says it has rendered only when the test lets it.
function slow(wc) {
  let let_go;
  const held = new Promise((resolve) => { let_go = resolve; });
  wc.answer = (code) => (code === paint.RENDERED ? held : true);
  return () => let_go(true);
}

// ── no blink ─────────────────────────────────────────────────────────────────

test('the view is built see-through and off screen', async () => {
  const { cloud, views } = await rig();
  cloud.open(PAGE);
  assert.equal(views[0].background, '#00000000');
  assert.equal(views[0].visible, false, 'attached, loading, not yet shown');
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`]);
});

test('openCloud: shown only once the page has rendered, answered only once it has drawn', async () => {
  const { ctx, channels, views, page } = await rig();
  let answered = null;
  const asking = channels['open-cloud'](page, { path: PAGE }).then((res) => { answered = res; });
  const view = views[0];
  const rendered = slow(view.webContents);
  await tick();
  assert.deepEqual(ctx.win.children, [view]);
  assert.equal(view.visible, false, 'loaded is not rendered');
  assert.equal(view.webContents.focused, 0, 'the keyboard stays where the user is looking');
  assert.equal(answered, null, 'the local page keeps its own wizard up meanwhile');
  assert.deepEqual(view.webContents.ran, [paint.RENDERED]);
  rendered();
  await asking;
  assert.equal(view.visible, true);
  assert.equal(view.webContents.focused, 1);
  assert.deepEqual(view.webContents.ran, [paint.RENDERED, paint.DRAWN], 'frames are counted on screen: a hidden view runs none');
  assert.deepEqual(answered, { ok: true });
});

test('a page that never says it rendered is shown anyway, after two and a half seconds', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { channels, views, page } = await rig();
  let answered = null;
  channels['open-cloud'](page, { path: PAGE }).then((res) => { answered = res; });
  const view = views[0];
  view.webContents.answer = () => new Promise(() => {});
  await tick();
  t.mock.timers.tick(paint.REVEAL_TIMEOUT_MS - 1);
  await tick();
  assert.equal(view.visible, false);
  t.mock.timers.tick(1);
  await tick();
  assert.equal(view.visible, true);
  assert.equal(answered, null, 'still waiting on its frames');
  t.mock.timers.tick(1200);
  await tick();
  assert.deepEqual(answered, { ok: true });
});

test('a page that fails to load: the failure page is what is shown, once IT has loaded', async () => {
  const { ctx, channels, views, page } = await rig();
  const View = ctx.WebContentsView;
  ctx.WebContentsView = class extends View {
    constructor(options) {
      super(options);
      const load = this.webContents.loadURL;
      this.webContents.loadURL = (url) => { load(url); return url.startsWith('data:') ? Promise.resolve() : Promise.reject(new Error('ERR_CONNECTION_REFUSED')); };
    }
  };
  const asking = channels['open-cloud'](page, { path: PAGE });
  const wc = views[0].webContents;
  await tick();
  assert.equal(views[0].visible, false);
  wc.handlers['did-fail-load']({}, -102, 'ERR_CONNECTION_REFUSED', `${HOSTED}${PAGE}`, true);
  assert.ok(wc.loaded.at(-1).startsWith('data:text/html'));
  assert.equal(views[0].visible, false);
  wc.onces['did-finish-load']();
  assert.deepEqual(await asking, { ok: true });
  assert.equal(views[0].visible, true);
});

test('a view already on screen is never hidden for its next page: the last frame stays', async () => {
  const { channels, views, page } = await rig();
  await channels['open-cloud'](page, { path: PAGE });
  await channels['open-cloud'](page, { path: '/devtools?project_id=4' });
  assert.deepEqual(views[0].seen, [false, true], 'hidden as built, shown once');
  assert.equal(views[0].webContents.focused, 2);
});

test('taken away before its page rendered: it never comes up, and a later page is its own turn', async () => {
  const { ctx, channels, views, cloud, page, sent } = await rig();
  const first = channels['open-cloud'](page, { path: PAGE });
  const rendered = slow(views[0].webContents);
  await tick();
  cloud.dismiss();
  rendered();
  assert.deepEqual(await first, { ok: true });
  assert.equal(views[0].visible, false);
  assert.deepEqual(inSight(ctx.win), []);
  assert.equal(changes(sent), 1);
  views[0].webContents.answer = () => true;
  await channels['open-cloud'](page, { path: '/devtools?project_id=4' });
  assert.equal(views.length, 1, 'the kept view');
  assert.equal(views[0].visible, true);
});

test('the gate comes up the same way: over the starting page, only once the sign-in page has rendered', async () => {
  const { views, cloud, jar } = await rig({ admitted: false });
  jar.answer = async () => json(401, {});
  await cloud.enter();
  const view = views[0];
  assert.deepEqual(view.webContents.loaded, [`${HOSTED}/login`]);
  await tick();
  assert.deepEqual(view.seen, [false, true]);
  assert.equal(cloud.admitted(), false);
});

// ── the page underneath ──────────────────────────────────────────────────────

test('while the view is up the page underneath is inert, and is let go with it', async () => {
  const { ctx, channels, cloud, page } = await rig();
  const local = ctx.win.webContents;
  local.insertCSS = async () => 'key';
  local.removeInsertedCSS = async () => {};
  local.removeListener = () => {};
  await channels['open-cloud'](page, { path: PAGE });
  assert.deepEqual(local.ran, ['document.documentElement.inert = true']);
  cloud.dismiss();
  assert.equal(local.ran.at(-1), 'document.documentElement.inert = false');
});

// ── the look ─────────────────────────────────────────────────────────────────

test('a path may carry the look, and only a look on the list', async () => {
  const table = [
    ['/devtools/projects?new=1&vt=dark&vp=iris', '/devtools/projects?new=1&vt=dark&vp=iris'],
    ['/devtools?project_id=41&vt=light&vp=classic', '/devtools?project_id=41&vt=light&vp=classic'],
    ['/devtools?project_id=41&vt=dark', '/devtools?project_id=41&vt=dark'],
    ['/devtools?vt=blue', null],
    ['/devtools?vt=', null],
    ['/devtools?vt=dark&vt=light', null],
    ['/devtools?vp=iris%22%3E', null],
    ['/devtools?vp=https:evil.com', null],
    ['/devtools?VT=anything', '/devtools?VT=anything'],
  ];
  for (const [raw, want] of table) assert.equal(cloudPath(raw), want, raw);
  assert.deepEqual(paint.LOOK_KEYS, { vt: ['light', 'dark'], vp: ['classic', 'iris'] });
});

test('what the shell opens itself carries the look: the system\'s until the local page has been seen', async () => {
  const { views, cloud, jar, ctx } = await rig({ admitted: false, nativeTheme: dark });
  jar.answer = async () => json(401, {});
  await cloud.enter();
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}/login?vt=dark&vp=iris`]);
  // The local page's own look, once known, wins over the system's — at the next launch too.
  paint.learn(ctx, { vt: 'light', vp: 'iris' });
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(ctx.appDir, paint.LOOK_FILE), 'utf8')), { vt: 'light', vp: 'iris' });
  views[0].webContents.handlers['will-navigate']({ preventDefault() {} }, `${HOSTED}/devtools/projects`);
  await tick();
  assert.equal(views[0].webContents.loaded.at(-1), `${HOSTED}/login?vt=light&vp=iris`);
});

test('the hosted sign-in is asked for the palette the shell pages are in, whatever was last seen', async () => {
  // Classic picked at the gate, before any local page was seen: the sign-in is Classic too.
  const first = await rig({ admitted: false, nativeTheme: dark });
  theme.writeTheme(first.ctx.appDir, 'classic');
  first.jar.answer = async () => json(401, {});
  await first.cloud.enter();
  assert.deepEqual(first.views[0].webContents.loaded, [`${HOSTED}/login?vt=dark&vp=classic`]);
  // The local page was last seen in Iris, and Classic was picked since.
  const later = await rig({ admitted: false, nativeTheme: dark });
  paint.learn(later.ctx, { vt: 'light', vp: 'iris' });
  theme.writeTheme(later.ctx.appDir, 'classic');
  later.jar.answer = async () => json(401, {});
  await later.cloud.enter();
  assert.deepEqual(later.views[0].webContents.loaded, [`${HOSTED}/login?vt=light&vp=classic`]);
});

test('the unreachable gate: its colours and its Retry carry the look', async () => {
  const { views, cloud, jar } = await rig({ admitted: false, nativeTheme: dark });
  jar.answer = async () => { throw new Error('offline'); };
  await cloud.enter();
  const page = html(views[0].webContents.loaded[0]);
  assert.match(page, /background:#0F1017;color:#EDEEF5/);
  assert.match(page, /id="retry" href="https:\/\/uat\.varic\.ai\/login\?vt=dark&amp;vp=iris"/);
  assert.match(html(errorPageUrl(HOSTED, `${HOSTED}/x`)), /background:#FDFDFE;color:#171A2C/);
});

test('the unreachable gate is drawn in Classic for someone who picked Classic', async () => {
  const { views, cloud, jar, ctx } = await rig({ admitted: false, nativeTheme: dark });
  theme.writeTheme(ctx.appDir, 'classic');
  jar.answer = async () => { throw new Error('offline'); };
  await cloud.enter();
  const page = html(views[0].webContents.loaded[0]);
  assert.match(page, /background:#0F1113;color:#E4E6E9/);
  assert.match(page, /id="retry"[^>]*background:#4A9470;color:#F4F5F6/);
  assert.match(html(errorPageUrl(HOSTED, `${HOSTED}/x`, { vp: 'classic' })), /background:#FFFFFF;color:#151310/);
});

test('a deep link and a page the local page asks for: the path\'s own look is kept and remembered', async () => {
  const { views, cloud, ctx } = await rig({ nativeTheme: dark });
  assert.equal(cloud.route('/devtools?project_id=3'), true);
  assert.equal(views[0].webContents.loaded.at(-1), `${HOSTED}/devtools?project_id=3&vt=dark&vp=iris`);
  cloud.open('/devtools/projects?new=1&vt=light&vp=classic');
  assert.equal(views[0].webContents.loaded.at(-1), `${HOSTED}/devtools/projects?new=1&vt=light&vp=classic`);
  assert.deepEqual(paint.look(ctx), { vt: 'light', vp: 'classic' });
  cloud.open('/devtools?project_id=3&vt=dark'); // no palette on the path: the app's own is sent
  assert.equal(views[0].webContents.loaded.at(-1), `${HOSTED}/devtools?project_id=3&vt=dark&vp=iris`);
  assert.deepEqual(paint.look(ctx), { vt: 'dark', vp: null });
});

test('the local page is asked for its look when it lists the projects; a shell page is not', async () => {
  const { ctx, channels, page } = await rig({ nativeTheme: light });
  const local = ctx.win.webContents;
  local.answer = () => ({ dark: true, palette: 'iris' });
  await channels['cloud-projects'](page);
  await tick();
  assert.deepEqual(paint.look(ctx), { vt: 'dark', vp: 'iris' });
  local.answer = () => ({ dark: false, palette: '"><script>' });
  await channels['cloud-projects'](page);
  await tick();
  assert.deepEqual(paint.look(ctx), { vt: 'light', vp: null }, 'only a listed palette is kept');
  local.url = 'data:text/html,starting';
  local.answer = () => ({ dark: true, palette: null });
  await channels['cloud-projects'](page);
  await tick();
  assert.equal(paint.look(ctx).vt, 'light');
  assert.ok(LOCAL.startsWith('http://127.0.0.1'));
});

test('a look nobody knows adds nothing; a kept file that is not a look is not one', async () => {
  const { ctx } = await rig();
  assert.equal(paint.look(ctx), null);
  assert.equal(paint.withLook(ctx, `${HOSTED}/login`), `${HOSTED}/login`);
  fs.writeFileSync(path.join(ctx.appDir, paint.LOOK_FILE), '{"vt":"javascript:alert(1)"}');
  assert.equal(paint.look({ ...ctx, nativeTheme: light }).vt, 'light');
  assert.equal(paint.withLook({ ...ctx, nativeTheme: dark }, 'data:text/html,x'), 'data:text/html,x');
});

test('the app\'s own pages and the window before them are drawn in the same look', async () => {
  assert.match(html(pageUrl('', { starting: true })), /background:#0F1017;color:#EDEEF5/);
  assert.match(html(pageUrl('', { starting: true, dark: false })), /background:#FDFDFE;color:#171A2C/);
  const ctx = { appRoot: '/app', appDir: fs.mkdtempSync(path.join(require('os').tmpdir(), 'look-')) };
  assert.equal(windowOptions({ ...ctx, nativeTheme: light }).backgroundColor, '#FDFDFE');
  assert.equal(windowOptions({ ...ctx, nativeTheme: dark }).backgroundColor, '#0F1017');
});

test('someone who picked Classic gets Classic from the first frame: the window, then its pages', async () => {
  assert.match(html(pageUrl('', { starting: true, palette: 'classic' })), /background:#0F1113;color:#E4E6E9/);
  assert.match(html(pageUrl('', { starting: true, dark: false, palette: 'classic' })), /background:#FFFFFF;color:#151310/);
  const ctx = { appRoot: '/app', appDir: fs.mkdtempSync(path.join(require('os').tmpdir(), 'look-')) };
  assert.equal(paint.palette(ctx), 'iris', 'nothing picked yet: the default');
  theme.writeTheme(ctx.appDir, 'classic');
  assert.equal(paint.palette(ctx), 'classic');
  assert.equal(windowOptions({ ...ctx, nativeTheme: light }).backgroundColor, '#FFFFFF');
  assert.equal(windowOptions({ ...ctx, nativeTheme: dark }).backgroundColor, '#0F1113');
});

test('a start shows the mark writing itself and no words; a sentence sits under the mark at rest', () => {
  const starting = html(pageUrl('', { starting: true }));
  assert.match(starting, /<svg[^>]*role="status" aria-label="Varic is loading"/);
  assert.match(starting, /class="bar"/);
  assert.equal(starting.replace(/<style>.*?<\/style>/, '').replace(/<title>.*?<\/title>/, '').replace(/<[^>]*>/g, '').trim(), '', 'nothing is written on it');
  const stopped = html(pageUrl('Varic was stopped before it finished starting.', { restart: true }));
  assert.match(stopped, /<svg[^>]*aria-hidden="true"/);
  assert.match(stopped, /Varic was stopped before it finished starting\.<br><button/);
  assert.doesNotMatch(stopped, /@keyframes|class="bar"/, 'the mark is at rest');
  assert.doesNotMatch(html(pageUrl('')), /<svg/, 'a blank page stays blank');
});

test('the mark on the starting page is the brand indigo, flat, whichever palette was picked', () => {
  for (const palette of ['iris', 'classic']) {
    const onDark = html(pageUrl('', { starting: true, palette }));
    assert.match(onDark, /<g class="fd" fill="#7D7AFF">/);
    assert.match(onDark, /\.bar i\{[^}]*background:#7D7AFF/);
    const onLight = html(pageUrl('', { starting: true, dark: false, palette }));
    assert.match(onLight, /<g class="fd" fill="#5E5CE6">/);
    assert.match(onLight, /\.bar i\{[^}]*background:#5E5CE6/);
    for (const page of [onDark, onLight]) assert.doesNotMatch(page, /1B6E86|20B2AA|3FD9C6|id="vg"/i, 'no teal, no gradient');
  }
});

test('Electron-free', async () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/cloudview-paint'), 'utf8')));
});

// The update strip under a cloud project (lib/updatestrip.js) is drawn in the local page's look:
// a look learned that differs from the one kept draws it again; the same look does not.
test('a new look learned tells the shell\'s own pages (ctx.onTheme)', () => {
  const appDir = fs.mkdtempSync(path.join(require('os').tmpdir(), 'paint-theme-'));
  let told = 0;
  const ctx = { appDir, onTheme: () => { told += 1; } };
  paint.learn(ctx, { vt: 'dark', vp: 'iris' });
  paint.learn(ctx, { vt: 'dark', vp: 'iris' });
  paint.learn(ctx, { vt: 'light', vp: 'iris' });
  assert.equal(told, 2);
  fs.rmSync(appDir, { recursive: true, force: true });
});
