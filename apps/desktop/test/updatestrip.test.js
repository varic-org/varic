// The update notice inside a cloud project (lib/updatestrip.js): a shell-drawn strip docked
// under the cloud view, with no bridge. Its states, its page, what its buttons ask, and when
// it is in sight.
//
// Run: node --test test/updatestrip.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { EventEmitter } = require('events');

const updates = require('../lib/updates');
const updatestrip = require('../lib/updatestrip');
const { stripState, stripUrl, behindServer, ASK, HEIGHT } = updatestrip;
const { accent, colours } = require('../lib/backend/page');

const html = (url) => decodeURIComponent(url.slice(url.indexOf(',') + 1));
const tick = () => new Promise((r) => setImmediate(r));

test('behind: the app on an older release than its server, and nothing else', () => {
  assert.deepEqual(behindServer('1.0.3', '1.0.4'), { app: '1.0.3', server: '1.0.4', key: '1.0.3->1.0.4' });
  assert.ok(behindServer('1.0.9', '1.1.0'));
  assert.ok(behindServer('0.9.9', '1.0.0'));
  for (const [a, s] of [['1.0.4', '1.0.4'], ['1.0.5', '1.0.4'], ['1.0.4-rc.1', '1.0.4'], [null, '1.0.4'], ['1.0.3', null]]) {
    assert.equal(behindServer(a, s), null, `${a} vs ${s}`);
  }
});

test('the states, highest first, one at a time', () => {
  const behind = behindServer('1.0.3', '1.0.4');
  const ready = stripState({ update: { version: '1.0.4', ready: true }, behind });
  assert.equal(ready.kind, 'ready');
  assert.equal(ready.text, 'Varic <b>v1.0.4</b> is ready.');
  assert.deepEqual(ready.main, { label: 'Update and restart', ask: 'update', aria: 'Update Varic to v1.0.4 and restart' });
  assert.equal(ready.key, '1.0.4:true');

  const found = stripState({ update: { version: '1.0.4', ready: false }, behind });
  assert.equal(found.kind, 'found');
  assert.equal(found.text, 'Varic <b>v1.0.4</b> is available.');
  assert.deepEqual(found.main, { label: 'Download…', ask: 'update' });
  assert.equal(found.key, '1.0.4:false');

  const b = stripState({ update: null, behind });
  assert.equal(b.kind, 'behind');
  assert.equal(b.text, 'This server is <b>v1.0.4</b>; this app is <b>v1.0.3</b>. Update the app to get what is new.');
  assert.deepEqual(b.main, { label: 'Download…', ask: 'download' });
  assert.equal(b.key, '1.0.3->1.0.4');

  const installing = stripState({ update: { version: '1.0.4', ready: true }, behind, installing: '1.0.4' });
  assert.equal(installing.kind, 'installing');
  assert.equal(installing.text, 'Installing Varic <b>v1.0.4</b>. It closes and reopens in about a minute.');
  assert.deepEqual(installing.main, { label: 'Installing…', disabled: true });
  assert.equal(installing.later, false);

  assert.equal(stripState({ update: null, behind: null }), null);
});

test('the page: a polite status, Later then the main button, in the shell\'s own colours', () => {
  for (const dark of [false, true]) {
    const c = colours(dark, 'iris');
    const a = accent(dark, 'iris');
    const page = html(stripUrl(stripState({ update: { version: '1.0.4', ready: true } }), { dark, palette: 'iris' }));
    assert.match(page, /<body role="status" aria-live="polite">/);
    assert.match(page, /<p>Varic <b>v1\.0\.4<\/b> is ready\.<\/p>/);
    const later = page.indexOf('id="later"');
    const go = page.indexOf('id="go"');
    assert.ok(later > 0 && go > later, 'tab order: Later, then the main button');
    assert.match(page, /<button type="button" id="later" data-ask="later" aria-label="Hide update notice until it changes">Later<\/button>/);
    assert.match(page, /<button type="button" id="go" data-ask="update" aria-label="Update Varic to v1\.0\.4 and restart">Update and restart<\/button>/);
    assert.ok(page.includes(`background:${c.fill}`) && page.includes(`border-top:1px solid ${c.soft}`), 'fill, soft hairline');
    assert.ok(page.includes(`#go{background:${a.bg};color:${a.fg}`), 'the accent button');
    assert.ok(page.includes(`#later:hover{background:${c.soft}}`));
    assert.ok(page.includes(`outline:2px solid ${a.bg};outline-offset:2px`), 'focus ring');
    assert.ok(page.includes(ASK));
  }
});

test('installing: the main button is disabled, and there is no Later', () => {
  const page = html(stripUrl(stripState({ update: { version: '1.0.4', ready: true }, installing: '1.0.4' }), { dark: false }));
  assert.match(page, /<button type="button" id="go" aria-disabled="true">Installing…<\/button>/);
  assert.doesNotMatch(page, /id="later"/);
  assert.match(page, /\[aria-disabled=true\]\{opacity:\.6/);
});

// --- the strip in the window -----------------------------------------------------------------

class FakeContents extends EventEmitter {
  constructor() { super(); this.loaded = []; }
  loadURL(url) { this.loaded.push(url); return Promise.resolve(); }
  setWindowOpenHandler(fn) { this.openHandler = fn; }
  close() { this.closed = true; }
}
class FakeView {
  constructor(opts) { this.opts = opts; this.webContents = new FakeContents(); this.visible = true; }
  setBounds(b) { this.bounds = b; }
  setVisible(v) { this.visible = v; }
}
class FakeWindow extends EventEmitter {
  constructor() { super(); this.children = []; this.contentView = { addChildView: (v) => this.children.push(v) }; }
  isDestroyed() { return false; }
  getContentSize() { return [1200, 772]; }
}

function rig(t, { server = null } = {}) {
  const appDir = fs.mkdtempSync(path.join(os.tmpdir(), 'updatestrip-'));
  t.after(() => fs.rmSync(appDir, { recursive: true, force: true }));
  const s = { installs: [], downloads: 0, fits: 0, reads: 0 };
  t.mock.method(updates, 'shellUpdateAvailable', () => null);
  t.mock.method(updates, 'readServerVersion', async () => { s.reads += 1; return server ? { version: server } : { offline: true }; });
  const theme = new EventEmitter();
  theme.shouldUseDarkColors = false;
  s.ctx = {
    appDir,
    appVersion: '1.0.3',
    nativeTheme: theme,
    WebContentsView: FakeView,
    installShellUpdate: () => { s.installs.push(1); return new Promise((r) => { s.finish = r; }); },
    openDownloadPage: () => { s.downloads += 1; },
  };
  s.strip = updatestrip.install(s.ctx);
  s.win = new FakeWindow();
  s.place = (win = s.win) => s.strip.place(win, () => { s.fits += 1; });
  s.view = () => s.win.children[0];
  s.page = () => html(s.view().webContents.loaded.at(-1));
  s.ask = (what) => {
    const e = { prevented: false, preventDefault() { this.prevented = true; } };
    s.view().webContents.emit('will-navigate', e, `${ASK}${what}`);
    return e;
  };
  return s;
}

test('nothing to say: no strip, no room taken', (t) => {
  const s = rig(t);
  s.place();
  assert.equal(s.strip.height(), 0);
  assert.ok(!s.view() || !s.view().visible);
});

test('an update found: docked at the bottom, full width, HEIGHT tall, and the cloud view refit', (t) => {
  const s = rig(t);
  s.place();
  const before = s.fits;
  s.ctx.onShellUpdate({ version: '1.0.4', ready: true });
  assert.equal(s.strip.height(), HEIGHT);
  assert.equal(HEIGHT, 32);
  assert.deepEqual(s.view().bounds, { x: 0, y: 772 - 32, width: 1200, height: 32 });
  assert.equal(s.view().visible, true);
  assert.ok(s.fits > before, 'the cloud view is told to make room');
  assert.match(s.page(), /is ready\./);
  assert.equal(s.view().opts.webPreferences.preload, undefined, 'no bridge');
  assert.equal(s.view().opts.webPreferences.sandbox, true);
});

test('hidden while the cloud view is away, and under the version block', (t) => {
  const s = rig(t);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: true });
  s.place();
  assert.equal(s.view().visible, true);
  s.strip.place(null);
  assert.equal(s.view().visible, false);
  s.place();
  const fits = s.fits;
  s.strip.block(true);
  assert.equal(s.view().visible, false);
  assert.equal(s.strip.height(), 0);
  assert.ok(s.fits > fits, 'the cloud view takes the room back');
  s.strip.block(false);
  assert.equal(s.view().visible, true);
});

test('opening a cloud view reads the server version fresh: behind shows the download', async (t) => {
  const s = rig(t, { server: '1.0.4' });
  s.place();
  await tick();
  assert.equal(s.reads, 1);
  assert.match(s.page(), /This server is <b>v1\.0\.4<\/b>; this app is <b>v1\.0\.3<\/b>/);
  s.place(); // the same view, another page: not opened again
  await tick();
  assert.equal(s.reads, 1);
  assert.equal(s.ask('download').prevented, true);
  assert.equal(s.downloads, 1);
  assert.equal(s.installs.length, 0);
});

test('a re-check that finds the server moved updates the strip', (t) => {
  const s = rig(t);
  s.place();
  s.ctx.onServerVersion({ version: '1.0.5' });
  assert.match(s.page(), /This server is <b>v1\.0\.5<\/b>/);
});

test('Update and restart: installing until the install says it could not, then back', async (t) => {
  const s = rig(t);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: true });
  s.place();
  s.ask('update');
  assert.equal(s.installs.length, 1);
  assert.match(s.page(), /Installing Varic <b>v1\.0\.4<\/b>/);
  s.ask('update'); // the disabled button asks nothing; a stale page's ask is not for this state
  assert.equal(s.installs.length, 1);
  s.finish({ ok: false, reason: 'no' });
  await tick();
  assert.match(s.page(), /is ready\./);
});

test('Download… on an update not yet downloaded asks the install (it opens the download page)', (t) => {
  const s = rig(t);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: false });
  s.place();
  s.ask('update');
  assert.equal(s.installs.length, 1);
  assert.doesNotMatch(s.page(), /Installing/);
});

test('Later hides it until what it is about changes', (t) => {
  const s = rig(t);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: false });
  s.place();
  s.ask('later');
  assert.equal(s.view().visible, false);
  assert.equal(s.strip.height(), 0);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: false });
  assert.equal(s.view().visible, false, 'the same key stays hidden');
  s.ctx.onShellUpdate({ version: '1.0.4', ready: true });
  assert.equal(s.view().visible, true, 'downloaded since: a new key');
  s.ask('later');
  s.ctx.onShellUpdate({ version: '1.0.5', ready: true });
  assert.equal(s.view().visible, true, 'a newer version');
});

test('anything else the page tries to load is stopped, and it opens no window', (t) => {
  const s = rig(t);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: true });
  s.place();
  const e = { prevented: false, preventDefault() { this.prevented = true; } };
  s.view().webContents.emit('will-navigate', e, 'https://evil.example/update');
  assert.equal(e.prevented, true);
  assert.equal(s.installs.length, 0);
  assert.deepEqual(s.view().webContents.openHandler({ url: `${ASK}update` }), { action: 'deny' });
});

test('drawn again when the theme changes', (t) => {
  const s = rig(t);
  s.ctx.onShellUpdate({ version: '1.0.4', ready: true });
  s.place();
  const was = s.view().webContents.loaded.length;
  s.ctx.nativeTheme.shouldUseDarkColors = true;
  s.ctx.nativeTheme.emit('updated');
  assert.equal(s.view().webContents.loaded.length, was + 1);
  assert.ok(s.page().includes(colours(true, null).fill));
  s.ctx.onTheme();
  assert.equal(s.view().webContents.loaded.length, was + 1, 'the same look is not loaded again');
});
