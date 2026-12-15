// First launch of the public app (lib/serverchoose.js `welcome`): no server yet, so the window
// opens on a shell page that asks for one — checked, confirmed natively, remembered, relaunched.
// Later, "Change server…" is a single field. The rules are lib/server.js's (server_none.test.js).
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
const { resolveEnvironment } = require('../lib/environments');

const PROD = resolveEnvironment('production', { VARIC_LANE_PRODUCTION_OTA_BASE: 'https://varic.example/desktop' });
const ACME = 'https://varic.acme.com';
let n = 0;
const fresh = () => `varic-${(n += 1)}.welcome.example`;
const later = () => new Promise((r) => setTimeout(r, 5));
const html = (url) => decodeURIComponent(url.split(',')[1]);

class FakeContents extends EventEmitter {
  constructor() { super(); this.loaded = []; this.ran = []; }
  loadURL(url) { this.loaded.push(url); return Promise.resolve(); }
  executeJavaScript(code) { this.ran.push(code); return Promise.resolve(); }
  setWindowOpenHandler(fn) { this.openHandler = fn; }
  focus() { this.focused = (this.focused || 0) + 1; }
  close() { this.closed = true; }
}
class FakeWindow extends EventEmitter {
  constructor(opts = {}) {
    super();
    this.opts = opts;
    this.webContents = new FakeContents();
    this.children = [];
    this.contentView = { addChildView: (v) => { this.children = [...this.children.filter((c) => c !== v), v]; } };
  }
  isDestroyed() { return !!this.gone; }
  getContentSize() { return [1000, 700]; }
  loadURL(url) { return this.webContents.loadURL(url); }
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

function shell(t, { stored = null, version = '1.2.3', response = 1 } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-welcome-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  if (stored) server.remember(dir, stored, 'chooser');
  const row = server.resolve({ baseDir: dir, fallback: PROD });
  const s = { dir, row, asked: [], relaunched: [], windows: [], opened: [], log: [] };
  s.win = new FakeWindow();
  s.ctx = {
    win: s.win, appVersion: '1.2.3', nativeTheme: { shouldUseDarkColors: false },
    shell: { openExternal: async (url) => { s.opened.push(url); } },
    dialog: { showMessageBox: async (w, opts) => { const o = opts || w; s.asked.push(o); s.log.push(`dialog ${o.buttons.join('/')}`); return { response }; } },
    BrowserWindow: class extends FakeWindow { constructor(opts) { super(opts); s.windows.push(this); } },
    WebContentsView: FakeView,
    showWindow: () => { s.shown = (s.shown || 0) + 1; },
    log: () => {},
  };
  const fetchFn = async (url) => {
    s.log.push(`fetch ${url}`);
    if (version === 'down') throw new Error('ECONNREFUSED');
    return new Response(JSON.stringify(version ? { version } : {}));
  };
  s.servers = serverchoose.install(s.ctx, { baseDir: dir, row, relaunch: () => s.relaunched.push(true), fetchFn });
  return s;
}
const ask = (view, query) => {
  let prevented = false;
  view.webContents.emit('will-navigate', { preventDefault: () => { prevented = true; } }, `${serverchoose.ASK}?${new URLSearchParams(query)}`);
  assert.ok(prevented, 'the page never leaves itself');
  return later();
};

// ── the page ────────────────────────────────────────────────────────────────

test('the welcome page: a labelled field, an inline alert, Connect, the setup link, no Cancel', () => {
  const page = html(serverchoose.welcomeUrl({ dark: false, appVersion: '1.2.3' }));
  assert.match(page, /<html lang="en">/);
  assert.match(page, /<title>Varic<\/title>/);
  assert.match(page, /Content-Security-Policy/);
  assert.match(page, /<h1>Connect to your Varic server<\/h1>/);
  assert.match(page, /Enter your Varic server's address to sign in\./);
  assert.match(page, /<label for="url">Server address<\/label>/);
  assert.match(page, /<input id="url"[^>]*autofocus[^>]*aria-describedby="msg"[^>]*inputmode="url"[^>]*autocomplete="off"[^>]*spellcheck="false"[^>]*placeholder="https:\/\/varic\.yourcompany\.com"/);
  assert.match(page, /<p id="msg" role="alert"><\/p>/);
  assert.match(page, /<button type="submit" id="go">Connect<\/button>/);
  assert.match(page, new RegExp(`<a id="setup" href="${serverchoose.ASK.replace(/[.?]/g, '\\$&')}\\?setup=1">No server yet\\? Set one up ↗</a>`));
  assert.match(page, /<footer>Varic 1\.2\.3<\/footer>/);
  assert.doesNotMatch(page, /Cancel|Escape|Varic Cloud|default server/);
  assert.ok(!page.includes('window.varic'), 'no bridge');
  const evil = html(serverchoose.welcomeUrl({ dark: true, appVersion: '<script>x' }));
  assert.ok(!evil.includes('<script>x'));
});

test('typed: an IP address is asked for by name', () => {
  assert.equal(serverchoose.typed('10.0.0.5').error, "Use the server's name, not its IP address.");
  assert.equal(serverchoose.typed('https://192.168.1.20:8443').error, "Use the server's name, not its IP address.");
  assert.equal(serverchoose.typed('[2001:db8::1]').error, "Use the server's name, not its IP address.");
  assert.equal(serverchoose.typed('http://10.0.0.5').error, 'Varic connects only to https servers.');
  assert.equal(serverchoose.typed('https://varic.acme.com/x').error, "That isn't a server address. Enter one like https://varic.yourcompany.com.");
  assert.deepEqual(serverchoose.typed('localhost:5495', true), { origin: 'https://localhost:5495' }, 'this machine, from source');
});

test('the single-field chooser (no default server): a labelled field with the current server, no radios', () => {
  const page = html(serverchoose.chooserUrl({ dark: false, own: ACME }));
  assert.doesNotMatch(page, /type="radio"|My company's server|Varic Cloud/);
  assert.match(page, /<label for="url">Server address<\/label>/);
  assert.match(page, new RegExp(`id="url"[^>]*value="${ACME}"`));
  assert.match(page, /id="cancel">Cancel<\/button><button type="submit" id="go">Continue/);
  const radios = html(serverchoose.chooserUrl({ dark: false, defaultName: 'uat.example', defaultHost: 'uat.example', own: '' }));
  assert.equal((radios.match(/type="radio"/g) || []).length, 2, 'a build with a default keeps both');
  assert.match(radios, /id="url"[^>]*aria-label="Server address"/);
});

// ── first launch ────────────────────────────────────────────────────────────

test('first launch: the welcome is a full-window view, focused, following resizes', (t) => {
  const s = shell(t);
  s.servers.welcome();
  const [view] = s.win.children;
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 1000, height: 700 });
  assert.equal(view.visible, true);
  assert.ok(view.webContents.focused >= 1);
  assert.match(html(view.webContents.loaded[0]), /Connect to your Varic server/);
  s.win.getContentSize = () => [800, 500];
  s.win.emit('resize');
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 800, height: 500 });
  s.servers.welcome();
  assert.equal(s.win.children.length, 1, 'one welcome');
  assert.deepEqual(view.webContents.openHandler({ url: 'https://evil.example/' }), { action: 'deny' });
});

test('Connect: checked, then the native confirm over the window, then remembered and relaunched', async (t) => {
  const s = shell(t);
  s.servers.welcome();
  const [view] = s.win.children;
  const host = fresh();
  await ask(view, { server: host });
  assert.deepEqual(s.log, [`fetch https://${host}/api/version/`, 'dialog Cancel/Connect']);
  assert.ok(view.webContents.ran.includes('checking("Checking…")'));
  assert.deepEqual(s.relaunched, [true]);
  assert.deepEqual([server.readStore(s.dir).origin, server.readStore(s.dir).via], [`https://${host}`, 'chooser']);
});

test('Cancel on the confirm: back on the welcome, the button again, no message', async (t) => {
  const s = shell(t, { response: 0 });
  s.servers.welcome();
  const [view] = s.win.children;
  await ask(view, { server: fresh() });
  assert.equal(view.webContents.ran.at(-1), 'answer("")');
  assert.deepEqual(s.relaunched, []);
  assert.equal(server.readStore(s.dir).origin, undefined);
});

test('inline errors on the welcome: empty, http, IP, unreachable, not Varic', async (t) => {
  for (const [version, typed, said] of [
    ['1.2.3', '', "Enter your server's address, like https://varic.yourcompany.com."],
    ['1.2.3', 'http://varic.acme.com', 'Varic connects only to https servers.'],
    ['1.2.3', '10.0.0.5', "Use the server's name, not its IP address."],
    ['down', 'varic.down.example', "Couldn't reach a Varic server at varic.down.example."],
    [null, 'varic.notvaric.example', "That address isn't a Varic server."],
  ]) {
    const s = shell(t, { version });
    s.servers.welcome();
    const [view] = s.win.children;
    await ask(view, { server: typed });
    assert.equal(view.webContents.ran.at(-1), `answer(${JSON.stringify(said)})`, typed);
    assert.deepEqual(s.asked, []);
  }
});

test('the setup link opens the server install guide in the browser', async (t) => {
  const s = shell(t);
  s.servers.welcome();
  const [view] = s.win.children;
  await ask(view, { setup: 1 });
  assert.deepEqual(s.opened, ['https://docs.varic.ai/install/server']);
  assert.deepEqual(view.webContents.openHandler({ url: `${serverchoose.ASK}?setup=1` }), { action: 'deny' });
  await later();
  assert.deepEqual(s.opened, ['https://docs.varic.ai/install/server', 'https://docs.varic.ai/install/server'], 'a Cmd-click too');
  assert.ok(fs.existsSync(path.join(__dirname, '../../docs/install/server.md')), 'the page it links to');
});

test('answer: setup opens the guide; no `where` is a typed address', async () => {
  const seen = [];
  const c = {
    row: { defaultOrigin: null, local: false }, run: server.serial(),
    say: (fn, text) => seen.push(`${fn}:${text}`), setup: () => seen.push('setup'),
    connect: async (origin) => { seen.push(`connect:${origin}`); return { ok: false, canceled: true }; },
  };
  await serverchoose.answer(`${serverchoose.ASK}?setup=1`, c);
  await serverchoose.answer(`${serverchoose.ASK}?server=varic.acme.com`, c);
  assert.deepEqual(seen, ['setup', 'checking:Checking…', `connect:${ACME}`, 'answer:']);
});

test('while there is no server, "Change server…" brings the welcome forward and opens no chooser', (t) => {
  const s = shell(t);
  s.servers.welcome();
  const [view] = s.win.children;
  const before = view.webContents.focused;
  assert.deepEqual(s.servers.choose(), { ok: true });
  assert.equal(s.windows.length, 0, 'no modal over the welcome');
  assert.equal(view.webContents.focused, before + 1);
});

test('a varic://connect link works on first launch, with no strip', async (t) => {
  const s = shell(t);
  s.servers.welcome();
  const host = fresh();
  await s.servers.link(`https://${host}`);
  assert.deepEqual(s.log, ['dialog Cancel/Connect', `fetch https://${host}/api/version/`]);
  assert.deepEqual(s.relaunched, [true]);
  assert.equal(s.win.children.length, 1, 'the welcome alone');
});

test('no server: no version check', async (t) => {
  const s = shell(t);
  assert.equal(await s.servers.check(), 'ok');
  assert.deepEqual(s.log, []);
});

test('once connected, "Change server…" is the single field with that server in it', (t) => {
  const s = shell(t, { stored: ACME });
  s.servers.choose();
  const page = html(s.windows[0].webContents.loaded[0]);
  assert.doesNotMatch(page, /type="radio"/);
  assert.match(page, new RegExp(`value="${ACME}"`));
});

test('main.js: no server opens the welcome — no sign-in, no version check, no services', () => {
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.match(main, /if \(server\.needsServer\(SERVER\)\) return void servers\.welcome\(\);\n\s+cloud\.enter\(\);\n\s+servers\.check\(\)/);
  assert.match(main, /onReady: \(\) => \{ if \(!server\.needsServer\(SERVER\)\) booted = startServices\(\); \}/);
  assert.match(main, /asks on first launch/);
});
