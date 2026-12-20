// The version block over the window (lib/serverchoose.js `check`): asked at each window, shown
// over everything when the app and its server cannot work together, and its three buttons. The
// rule itself and the page's words are test/versiongate.test.js's.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { EventEmitter } = require('events');

const server = require('../lib/server');
const serverchoose = require('../lib/serverchoose');
const { withOtaUrls } = require('../lib/environments');
const { platformKey } = require('../lib/releases');

const LANE = withOtaUrls('uat', { apiUrl: 'https://app.varic.example', otaBase: 'https://varic.example/desktop', label: 'UAT' });
let n = 0;
const later = () => new Promise((r) => setTimeout(r, 5));

class FakeContents extends EventEmitter {
  constructor() { super(); this.loaded = []; this.ran = []; }
  loadURL(url) { this.loaded.push(url); return Promise.resolve(); }
  executeJavaScript(code) { this.ran.push(code); return Promise.resolve(); }
  insertCSS() { return Promise.resolve('key'); }
  removeInsertedCSS() { return Promise.resolve(); }
  isDestroyed() { return false; }
  focus() { this.focused = (this.focused || 0) + 1; }
  setWindowOpenHandler(fn) { this.openHandler = fn; }
  close() { this.closed = true; }
}
class FakeWindow extends EventEmitter {
  constructor() {
    super();
    this.webContents = new FakeContents();
    this.children = [];
    this.contentView = {
      addChildView: (v) => { this.children = [...this.children.filter((c) => c !== v), v]; },
      removeChildView: (v) => { this.children = this.children.filter((c) => c !== v); },
    };
  }
  isDestroyed() { return !!this.gone; }
  getContentSize() { return [1000, 700]; }
  focus() {}
  show() {}
  close() { this.gone = true; this.emit('closed'); }
}
class FakeView {
  constructor() { this.webContents = new FakeContents(); }
  setBackgroundColor() {}
  setBounds(b) { this.bounds = b; }
  setVisible(v) { this.visible = v; }
}

/** A shell on its own server (a fresh host each time: version answers are kept per launch).
 *  `answers` is what the server's /api/version/ says, one per ask (the last one repeats). */
function shell(t, { app = '0.2.47', answers, managed = false, download = true, hold = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-block-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const origin = `https://block-${(n += 1)}.example`;
  server.remember(dir, origin, 'link');
  const row = server.resolve({ baseDir: dir, fallback: LANE, managed: managed ? origin : '' });
  if (!download) row.releasesBase = 'http://insecure.example/desktop';
  const s = { dir, origin, row, opened: [], asked: 0, windows: [], logged: [], held: [] };
  const queue = [...answers];
  const fetchFn = async () => {
    s.asked += 1;
    if (hold) return new Promise((r) => { s.held.push((a) => r(new Response(JSON.stringify(a)))); });
    const a = queue.length > 1 ? queue.shift() : queue[0];
    if (a === 'down') throw new Error('ECONNREFUSED');
    return new Response(JSON.stringify(a));
  };
  s.win = new FakeWindow();
  s.ctx = {
    win: s.win, appVersion: app, nativeTheme: { shouldUseDarkColors: false },
    shell: { openExternal: async (url) => { s.opened.push(url); } },
    dialog: { showMessageBox: async () => ({ response: 0 }) },
    BrowserWindow: class extends FakeWindow { constructor() { super(); s.windows.push(this); } loadURL(u) { return this.webContents.loadURL(u); } },
    WebContentsView: FakeView,
    showWindow: () => {},
    log: (entry) => s.logged.push(entry.line),
  };
  s.servers = serverchoose.install(s.ctx, { baseDir: dir, row, relaunch: () => {}, fetchFn, personal: () => { s.home = true; s.servers.gate(false, false); } });
  s.servers.gate(false, true); // a team page is in front
  return s;
}
const page = (view) => decodeURIComponent(view.webContents.loaded.at(-1).split(',')[1]);
const ask = (view, what) => {
  view.webContents.emit('will-navigate', { preventDefault() {} }, `${serverchoose.ASK}?${what}=1`);
  return later();
};

test('compatible, offline or unknown: no block', async (t) => {
  for (const answers of [[{ version: '0.2.40', min_app_version: '0.2.0' }], ['down'], [{}], [{ version: '0.3.0', min_app_version: 'v0.3.0' }]]) {
    const s = shell(t, { answers });
    assert.equal(await s.servers.check(), 'ok');
    assert.deepEqual(s.win.children, [], JSON.stringify(answers));
  }
});

test('app too old: a full-window block over everything, Download opens the matching version\'s page', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }] });
  s.win.contentView.addChildView({ id: 'cloud' });
  assert.equal(await s.servers.check(), 'older');
  const block = s.win.children.at(-1);
  assert.deepEqual(block.bounds, { x: 0, y: 0, width: 1000, height: 700 });
  assert.match(page(block), /Update Varic to use this server/);
  assert.match(page(block), /Download Varic/);
  await ask(block, 'download');
  const platform = platformKey();
  assert.deepEqual(s.opened, [`https://varic.example/desktop/versions.html?v=0.2.47${platform ? `&platform=${platform}` : ''}`]);
  assert.equal(s.win.children.at(-1), block, 'it stays');
});

test('the block stays on top as the gate puts the strip back, and follows a resize', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }] });
  await s.servers.check();
  const block = s.win.children.at(-1);
  s.win.contentView.addChildView({ id: 'rebuilt cloud view' });
  s.servers.gate(true, true);
  assert.equal(s.win.children.at(-1), block);
  s.win.getContentSize = () => [800, 500];
  s.win.emit('resize');
  assert.deepEqual(block.bounds, { x: 0, y: 0, width: 800, height: 500 });
});

test('the block takes the focus, and again whenever the window does; the page under it is inert', async (t) => {
  const s = shell(t, { app: '0.3.0', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }, { version: '0.3.1', min_app_version: '0.3.0' }] });
  await s.servers.check();
  const block = s.win.children.at(-1);
  const before = block.webContents.focused;
  assert.ok(before >= 1);
  s.win.emit('focus');
  assert.equal(block.webContents.focused, before + 1);
  assert.ok(s.win.webContents.ran.includes('document.documentElement.inert = true'));
  await ask(block, 'recheck');
  assert.ok(!s.win.children.includes(block));
  assert.equal(s.win.webContents.ran.at(-1), 'document.documentElement.inert = false');
  s.win.emit('focus');
  assert.equal(block.webContents.focused, before + 1, 'lifted: the window keeps its own focus');
});

test('signed in, a cloud view shown over the window puts the block back on top (the gate says down)', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }] });
  await s.servers.check();
  const block = s.win.children.at(-1);
  s.win.contentView.addChildView({ id: 'cloud view, rebuilt' });
  s.servers.gate(false, true);
  assert.equal(s.win.children.at(-1), block);
});

test('this computer\'s page is never blocked, and the block has a way back to it, managed or not', async (t) => {
  for (const managed of [false, true]) {
    const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }], managed });
    s.servers.gate(false, false);
    assert.equal(await s.servers.check(), 'older');
    assert.deepEqual(s.win.children, [], 'the local page is in front');
    s.servers.gate(false, true);
    const block = s.win.children.at(-1);
    assert.match(page(block), /Use this computer/);
    await ask(block, 'personal');
    assert.equal(s.home, true);
    assert.ok(!s.win.children.includes(block));
    assert.equal(s.win.webContents.ran.at(-1), 'document.documentElement.inert = false');
    s.servers.gate(false, true);
    assert.equal(s.win.children.length, 1, 'and it is back with the team page');
  }
});

test('a server whose facts disagree blocks no one, and says so in the log', async (t) => {
  const s = shell(t, { app: '0.1.0', answers: [{ version: '0.3.0', min_app_version: '0.4.0' }] });
  assert.equal(await s.servers.check(), 'ok');
  assert.deepEqual(s.win.children, []);
  assert.match(s.logged.join('\n'), /min_app_version 0\.4\.0 above its own version 0\.3\.0/);
});

test('only the latest check counts: an older reply landing last changes nothing', async (t) => {
  const s = shell(t, { app: '0.3.0', answers: [], hold: true });
  const first = s.servers.check();
  await later();
  const second = s.servers.check();
  await later();
  s.held[1]({ version: '0.3.1', min_app_version: '0.3.0' });
  assert.equal(await second, 'ok');
  s.held[0]({ version: '0.2.47', min_app_version: '0.2.0' });
  await first;
  assert.deepEqual(s.win.children, [], 'the stale "too new" never blocks');
});

test('a release feed that is not https: no Download button, and nothing opens', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }], download: false });
  await s.servers.check();
  const block = s.win.children.at(-1);
  assert.doesNotMatch(page(block), /Download Varic/);
  await ask(block, 'download');
  assert.deepEqual(s.opened, []);
});

test('app too new: Check again asks afresh; still behind says so, caught up lifts the block', async (t) => {
  const behind = { version: '0.2.47', min_app_version: '0.2.0' };
  const s = shell(t, { app: '0.3.0', answers: [behind, behind, { version: '0.3.1', min_app_version: '0.3.0' }] });
  assert.equal(await s.servers.check(), 'newer');
  const block = s.win.children.at(-1);
  assert.match(page(block), /This app is newer than your server/);
  assert.deepEqual([...page(block).matchAll(/<button[^>]*>([^<]*)<\/button>/g)].map((m) => m[1]), ['Download Varic 0.2', 'Check again', 'Change server…', 'Use this computer']);
  assert.doesNotMatch(page(block), /Varic Cloud/);
  await ask(block, 'recheck');
  assert.equal(s.asked, 2);
  assert.equal(block.webContents.ran.at(-1), 'still("Still on 0.2.47.")');
  assert.equal(s.win.children.at(-1), block);
  await ask(block, 'recheck');
  assert.equal(s.asked, 3);
  assert.ok(!s.win.children.includes(block), 'lifted');
  assert.ok(block.webContents.closed);
  s.servers.gate(true, true);
  assert.ok(!s.win.children.includes(block), 'and not put back');
});

test('Change server on the block opens the chooser; under MDM the block has none', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }] });
  await s.servers.check();
  await ask(s.win.children.at(-1), 'open');
  assert.equal(s.windows.length, 1);
  const m = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }], managed: true });
  assert.equal(await m.servers.check(), 'older');
  assert.doesNotMatch(page(m.win.children.at(-1)), /Change server/);
});

test('a new window is blocked too, without asking the server again', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }] });
  await s.servers.check();
  s.win.close();
  s.ctx.win = s.win = new FakeWindow();
  assert.equal(await s.servers.check(), 'older');
  assert.equal(s.win.children.length, 1);
  assert.equal(s.asked, 1);
});

test('main.js: each window asks; Forget is the app page\'s only', () => {
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.match(main, /\}\);\n\s+servers\.check\(\)\.catch/);
  assert.match(main, /ipcMain\.handle\('forget-server', \(e, args\) => \(fromAppWindow\(e\) \? server\.forget\(BASE_DIR, SERVER, args && args\.origin\) : \{ ok: false, error: 'Not allowed\.' \}\)\);/);
});

// The update strip under a cloud project (lib/updatestrip.js) hides while the block is up.
test('the block says when it goes up and comes down', async (t) => {
  const s = shell(t, { app: '0.1.9', answers: [{ version: '0.2.47', min_app_version: '0.2.0' }, { version: '0.2.47', min_app_version: '0.1.0' }] });
  const told = [];
  const servers = serverchoose.install(s.ctx, { baseDir: s.dir, row: s.row, relaunch: () => {}, fetchFn: async () => new Response(JSON.stringify({ version: '0.2.47', min_app_version: told.length ? '0.1.0' : '0.2.0' })), onBlock: (up) => told.push(up) });
  servers.gate(false, true);
  assert.equal(await servers.check(), 'older');
  assert.deepEqual(told, [true]);
  const block = s.win.children.at(-1);
  await ask(block, 'recheck');
  assert.deepEqual(told, [true, false]);
});
