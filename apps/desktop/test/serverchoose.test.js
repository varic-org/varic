// The shell's ways of changing server (lib/serverchoose.js): the `varic://connect` link, the
// chooser, the "Change server" strip under the sign-in, and the menu item. The rules they apply
// are lib/server.js's (test/server_connect.test.js).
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
const menus = require('../lib/menus');
const { withOtaUrls } = require('../lib/environments');

const LANE = withOtaUrls('uat', { apiUrl: 'https://app.varic.example', otaBase: 'https://varic.example/desktop', label: 'UAT' });
const ACME = 'https://varic.acme.com';
let n = 0;
const fresh = () => `varic-${(n += 1)}.shell.example`; // a host never asked before
const later = () => new Promise((r) => setTimeout(r, 5));

class FakeContents extends EventEmitter {
  constructor() { super(); this.loaded = []; this.ran = []; }
  loadURL(url) { this.loaded.push(url); return Promise.resolve(); }
  executeJavaScript(code) { this.ran.push(code); return Promise.resolve(); }
  setWindowOpenHandler(fn) { this.openHandler = fn; }
  close() { this.closed = true; }
}
class FakeWindow extends EventEmitter {
  constructor(opts = {}) { super(); this.opts = opts; this.webContents = new FakeContents(); this.children = []; this.contentView = { addChildView: (v) => { this.children = [...this.children.filter((c) => c !== v), v]; } }; }
  isDestroyed() { return !!this.gone; }
  getContentSize() { return [1000, 700]; }
  loadURL(url) { return this.webContents.loadURL(url); }
  focus() { this.focused = (this.focused || 0) + 1; }
  show() { this.visible = true; }
  close() { this.gone = true; this.emit('closed'); }
}
class FakeView {
  constructor() { this.webContents = new FakeContents(); }
  setBackgroundColor() {}
  setBounds(b) { this.bounds = b; }
  setVisible(v) { this.visible = v; }
}

/**
 * The shell over a fake Electron. `dialog` answers `response` at once, or with `hold: true`
 * waits for `s.answer(response)`. `fetchFn` answers `version` ('down', null or a string), or
 * with `holdFetch: true` waits for `s.reply()`. `log` is every fetch and dialog, in order.
 */
function shell(t, { managed = '', version = '1.2.3', response = 1, hold = false, holdFetch = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-shell-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  server.remember(dir, ACME, 'link');
  server.remember(dir, 'https://app.varic.example', 'switch');
  const row = server.resolve({ baseDir: dir, fallback: LANE, managed });
  const s = { dir, asked: [], parents: [], relaunched: [], windows: [], log: [], clock: 1000 };
  const answerFetch = async () => {
    if (version === 'down') throw new Error('ECONNREFUSED');
    return new Response(JSON.stringify(version ? { version } : {}));
  };
  const fetchFn = (url) => {
    s.log.push(`fetch ${url}`);
    if (!holdFetch) return answerFetch();
    return new Promise((r) => { s.reply = () => r(answerFetch()); });
  };
  s.win = new FakeWindow();
  s.ctx = {
    win: s.win, appDir: dir, nativeTheme: { shouldUseDarkColors: false },
    dialog: {
      showMessageBox: (w, opts) => {
        const o = opts || w;
        s.asked.push(o);
        s.parents.push(opts ? w : null);
        s.log.push(`dialog ${o.buttons.join('/')}`);
        if (!hold || o.type === 'warning') return Promise.resolve({ response });
        return new Promise((r) => { s.answer = (resp) => r({ response: resp }); });
      },
    },
    BrowserWindow: class extends FakeWindow { constructor(opts) { super(opts); s.windows.push(this); } },
    WebContentsView: FakeView,
    showWindow: () => { s.shown = (s.shown || 0) + 1; },
    log: () => {},
  };
  s.servers = serverchoose.install(s.ctx, { baseDir: dir, row, relaunch: () => s.relaunched.push(true), fetchFn, now: () => s.clock,
    personal: () => { s.home = (s.home || 0) + 1; }, land: (ws) => { s.landed = [...(s.landed || []), ws]; }, landNext: (origin, ws) => { s.next = [origin, ws, s.relaunched.length]; } });
  return s;
}

// The chooser asks by navigating to ASK; the shell answers with executeJavaScript.
const go = (s, query) => {
  const chooser = s.windows.at(-1);
  let prevented = false;
  chooser.webContents.emit('will-navigate', { preventDefault: () => { prevented = true; } }, `${serverchoose.ASK}?${new URLSearchParams(query)}`);
  assert.ok(prevented, 'the chooser never leaves its own page');
  return later();
};
const said = (s) => s.windows.at(-1).webContents.ran.at(-1);

// ── what the person types ───────────────────────────────────────────────────

test('the chooser reads an address the way a person types one', () => {
  assert.deepEqual(serverchoose.typed('varic.acme.com'), { origin: ACME });
  assert.deepEqual(serverchoose.typed('  https://Varic.Acme.com/ '), { origin: ACME });
  assert.deepEqual(serverchoose.typed('https://varic.acme.com:443'), { origin: ACME });
  assert.match(serverchoose.typed('http://varic.acme.com').error, /only to https/);
  assert.match(serverchoose.typed('').error, /Enter your server's address/);
  assert.match(serverchoose.typed('https://varic.acme.com/login').error, /isn't a server address/);
  // This machine: only run from source.
  assert.ok(serverchoose.typed('localhost:5495').error);
  assert.deepEqual(serverchoose.typed('localhost:5495', true), { origin: 'https://localhost:5495' });
});

test('the shell pages print what they are given as text, never markup', () => {
  const html = decodeURIComponent(serverchoose.chooserUrl({ dark: true, defaultName: '<b>x', defaultHost: 'a"b', own: '"><script>' }).split(',')[1]);
  assert.ok(!html.includes('<b>x') && !html.includes('"><script>'));
  assert.match(html, /Content-Security-Policy/);
  const strip = decodeURIComponent(serverchoose.stripUrl({ dark: false, host: '<i>h' }).split(',')[1]);
  assert.ok(!strip.includes('<i>h'));
  assert.ok(strip.includes(`href="${serverchoose.ASK}?open=1"`));
});

// ── the link ────────────────────────────────────────────────────────────────

test('a link: the confirm comes before any request; Cancel, and the same link is quiet for a minute', async (t) => {
  const s = shell(t, { response: 0 });
  const origin = `https://${fresh()}`;
  assert.deepEqual(await s.servers.link(origin), { ok: false, canceled: true });
  assert.deepEqual(s.log, ['dialog Cancel/Connect'], 'nothing was sent to the server');
  assert.equal(await s.servers.link(origin), null);
  s.clock += serverchoose.QUIET_MS - 1;
  assert.equal(await s.servers.link(origin), null);
  s.clock += 2;
  await s.servers.link(origin);
  assert.equal(s.asked.length, 2);
});

test('a link: Connect, then the server is checked; not a Varic server → said natively, nothing saved', async (t) => {
  const s = shell(t, { version: null });
  const host = fresh();
  await s.servers.link(`https://${host}`);
  assert.deepEqual(s.log, ['dialog Cancel/Connect', `fetch https://${host}/api/version/`, 'dialog OK']);
  assert.equal(s.asked.at(-1).message, "That address isn't a Varic server.");
  assert.deepEqual(s.relaunched, []);
  assert.equal(server.readStore(s.dir).origin, 'https://app.varic.example');
});

test('a link it cannot use is refused aloud, once a minute; the current server just comes forward', async (t) => {
  const s = shell(t);
  await s.servers.link('http://varic.evil.example');
  await s.servers.link('http://varic.evil.example');
  assert.equal(s.asked.length, 1);
  assert.equal(s.asked[0].type, 'warning');
  assert.match(s.asked[0].message, /not a Varic server address/);
  assert.ok(!s.asked[0].message.includes('evil'), 'what a page sent is never printed');
  s.clock += serverchoose.LINK_COOLDOWN_MS;
  await s.servers.link('https://app.varic.example');
  assert.equal(s.shown, 1);
  assert.equal(s.asked.length, 1);
});

// A page that can fire links must not get a fresh dialog per Cancel by varying the value.
test('after a Cancel or refusal, every link is dropped for the cooldown — other hosts, other spellings', async (t) => {
  const s = shell(t, { response: 0 });
  await s.servers.link('https://a1.evil.example');
  assert.equal(s.asked.length, 1);
  for (const raw of ['https://a2.evil.example', 'https://A1.evil.example', 'https://a1.evil.example/', 'http://x.example', `https://${fresh()}`]) {
    assert.equal(await s.servers.link(raw), null, raw);
  }
  assert.equal(s.asked.length, 1, 'no dialog within the cooldown');
  s.clock += serverchoose.LINK_COOLDOWN_MS + 1;
  // Past it: another server is asked; the one cancelled is still quiet for its minute.
  assert.equal(await s.servers.link('https://a1.evil.example'), null);
  await s.servers.link('https://a2.evil.example');
  assert.equal(s.asked.length, 2);
  // A refusal starts the cooldown too.
  s.clock += serverchoose.LINK_COOLDOWN_MS + 1;
  await s.servers.link('http://refused.example');
  assert.equal(s.asked.at(-1).type, 'warning');
  assert.equal(await s.servers.link(`https://${fresh()}`), null);
});

test('the per-server quiet is keyed by origin and holds at most QUIET_MAX servers, oldest out first', async (t) => {
  const s = shell(t, { response: 0 });
  const hosts = Array.from({ length: serverchoose.QUIET_MAX + 1 }, () => `https://${fresh()}`);
  for (const h of hosts) {
    await s.servers.link(h);
    s.clock += serverchoose.LINK_COOLDOWN_MS + 1;
  }
  assert.equal(s.asked.length, hosts.length);
  // The newest are still quiet; the very first was evicted and is asked again.
  assert.equal(await s.servers.link(hosts.at(-1)), null);
  await s.servers.link(hosts[0]);
  assert.equal(s.asked.length, hosts.length + 1);
});

test('MDM: a link and the chooser both get the short refusal, and Back with no strip', async (t) => {
  const s = shell(t, { managed: ACME });
  await s.servers.link(`https://${fresh()}`);
  assert.equal(s.asked[0].message, "Your organisation manages this app's server.");
  assert.deepEqual(await s.servers.choose(), { ok: false, error: "Your organisation manages this app's server." });
  assert.equal(s.windows.length, 0);
  s.servers.gate(true);
  assert.equal(s.win.children.length, 1);
  assert.match(decodeURIComponent(s.win.children[0].webContents.loaded[0]), /Back<\/a>/);
});

// ── one dialog at a time, each caller its own answer ────────────────────────
// Three ways in — a link (L), the page's switch (P), the chooser (C). While one's dialog is
// open, another gets a busy refusal (P, C) or is dropped (L, not quieted) — never the open
// one's answer — and the open one still gets its own.

const opens = {
  L: async (s) => ({ done: s.servers.link(`https://${fresh()}`), buttons: 'Cancel/Connect' }),
  P: async (s) => ({ done: s.servers.switchTo(ACME), buttons: 'Cancel/Switch' }),
  C: async (s) => { s.servers.choose(); const done = go(s, { where: 'own', server: fresh() }); return { done, buttons: 'Cancel/Connect', chooser: true }; },
};
const arrives = {
  L: async (s) => assert.equal(await s.servers.link(`https://${fresh()}`), null),
  P: async (s) => assert.deepEqual(await s.servers.switchTo(ACME), { ok: false, busy: true, error: server.BUSY }),
  C: async (s) => {
    if (s.windows.length === 0 || s.windows.at(-1).gone) s.servers.choose();
    await go(s, { where: 'own', server: fresh() });
    assert.match(said(s), /answer\("Answer the open dialog first\."\)/);
  },
};
for (const first of Object.keys(opens)) {
  for (const second of Object.keys(arrives)) {
    if (first === second && first !== 'L') continue;
    test(`one at a time: ${second} while ${first}'s dialog is open`, async (t) => {
      const s = shell(t, { hold: true, response: 0 });
      const open = await opens[first](s);
      await later();
      assert.equal(s.asked.length, 1);
      await arrives[second](s);
      assert.equal(s.asked.length, 1, 'no second dialog');
      s.answer(0);
      const res = await open.done;
      await later(); // the chooser's own run settles after its navigation is answered
      if (!open.chooser) assert.deepEqual(res, { ok: false, canceled: true }, 'the first caller gets its own answer');
      assert.deepEqual(s.relaunched, []);
      // Free again: the next one is asked.
      s.ctx.dialog.showMessageBox = async (w, opts) => { s.asked.push(opts || w); return { response: 0 }; };
      assert.deepEqual(await s.servers.switchTo(ACME), { ok: false, canceled: true });
    });
  }
}

// ── the chooser ─────────────────────────────────────────────────────────────

test('the chooser: a sheet on the window, no bridge, shown once loaded, one at a time', (t) => {
  const s = shell(t);
  assert.deepEqual(s.servers.choose(), { ok: true });
  const [chooser] = s.windows;
  assert.equal(chooser.opts.parent, s.win);
  assert.equal(chooser.opts.modal, true);
  assert.equal(chooser.opts.webPreferences.preload, undefined, 'no bridge');
  assert.equal(chooser.opts.webPreferences.sandbox, true);
  assert.deepEqual(chooser.webContents.openHandler({ url: 'https://evil.example/' }), { action: 'deny' });
  assert.match(decodeURIComponent(chooser.webContents.loaded[0]), /Where is your Varic\?/);
  assert.ok(!chooser.visible, 'hidden until its page has loaded');
  chooser.webContents.emit('did-finish-load');
  assert.ok(chooser.visible);
  s.servers.choose();
  assert.equal(s.windows.length, 1, 'one chooser');
});

test('the chooser checks first, then confirms over itself; what it navigates to is never loaded', async (t) => {
  const s = shell(t);
  s.servers.choose();
  const chooser = s.windows[0];
  chooser.webContents.emit('will-navigate', { preventDefault() {} }, 'https://evil.example/');
  await go(s, { where: 'own', server: 'http://varic.new.example' });
  assert.match(said(s), /answer\(.*only to https/);
  const host = fresh();
  await go(s, { where: 'own', server: host });
  assert.deepEqual(s.log, [`fetch https://${host}/api/version/`, 'dialog Cancel/Connect']);
  assert.equal(s.parents[0], chooser);
  assert.equal(s.relaunched.length, 1);
  assert.equal(server.readStore(s.dir).via, 'chooser');
});

// answer(): what the chooser asked, with every effect a fake.
test('answer: cancel closes, open opens, a bad address is said, busy is said, the current server closes', async () => {
  const seen = [];
  const run = server.serial();
  const c = (res) => ({
    row: { defaultOrigin: 'https://app.varic.example', local: false }, run,
    say: (fn, text) => seen.push(`${fn}:${text}`), choose: () => seen.push('choose'), close: () => seen.push('close'),
    showWindow: () => seen.push('show'), connect: async (origin) => { seen.push(`connect:${origin}`); return res; },
  });
  const ask = (q, res) => serverchoose.answer(`${serverchoose.ASK}?${new URLSearchParams(q)}`, c(res));
  await ask({ cancel: 1 });
  await ask({ open: 1 });
  await ask({ where: 'own', server: 'http://x.example' });
  await ask({ where: 'default' }, { ok: true, current: true });
  await ask({ where: 'own', server: 'x.example' }, { ok: false, error: 'nope' });
  assert.deepEqual(seen, [
    'close', 'choose', 'answer:Varic connects only to https servers.',
    'checking:Checking…', 'connect:https://app.varic.example', 'close', 'show',
    'checking:Checking…', 'connect:https://x.example', 'answer:nope',
  ]);
  seen.length = 0;
  let release;
  const open = run(() => new Promise((r) => { release = r; }));
  await ask({ where: 'own', server: 'x.example' });
  assert.deepEqual(seen, [`answer:${server.BUSY}`]);
  release({ ok: true });
  await open;
});

test('the chooser: a server that is not up is said inline; the current one closes it; Cancel closes it', async (t) => {
  const s = shell(t, { version: 'down' });
  s.servers.choose();
  const host = fresh();
  await go(s, { where: 'own', server: host });
  assert.ok(said(s).includes(`Couldn't reach a Varic server at ${host}.`));
  assert.deepEqual(s.asked, []);
  await go(s, { where: 'default' });
  assert.ok(s.windows[0].gone);
  s.servers.choose();
  await go(s, { cancel: 1 });
  assert.ok(s.windows[1].gone);
  assert.deepEqual(s.relaunched, []);
});

test('Escape while "Checking…" ends the connect: no confirm afterwards, and the next one is free', async (t) => {
  const s = shell(t, { holdFetch: true });
  s.servers.choose();
  const chooser = s.windows[0];
  go(s, { where: 'own', server: fresh() });
  await later();
  assert.match(said(s), /checking\(/);
  await go(s, { cancel: 1 }); // Escape and Cancel both send this
  assert.ok(chooser.gone);
  s.reply();
  await later();
  assert.deepEqual(s.asked, [], 'no dialog, least of all on a window that is gone');
  assert.deepEqual(s.relaunched, []);
  s.ctx.dialog.showMessageBox = async (w, opts) => { s.asked.push(opts || w); return { response: 0 }; };
  assert.deepEqual(await s.servers.switchTo(ACME), { ok: false, canceled: true });
});

test('a link to the server in use opens its side, with no dialog, managed or not; any other notes it for the restart', async (t) => {
  const here = shell(t);
  assert.deepEqual(await here.servers.link('https://app.varic.example', 12), { ok: true, current: true });
  assert.deepEqual([here.landed, here.asked, here.relaunched, here.next], [[12], [], [], undefined]);
  assert.equal(await here.servers.link('https://app.varic.example', 13), null, 'a page cannot keep switching it');
  here.clock += serverchoose.LINK_COOLDOWN_MS + 1;
  await here.servers.link('https://app.varic.example', 13);
  assert.deepEqual(here.landed, [12, 13]);
  const managed = shell(t, { managed: ACME });
  await managed.servers.link(ACME, 3);
  assert.deepEqual([managed.landed, managed.asked], [[3], []]);

  const other = shell(t);
  await other.servers.link(ACME, 12);
  assert.deepEqual([other.next, other.relaunched, other.landed], [[ACME, 12, 0], [true], undefined], 'noted before the relaunch');
  const no = shell(t, { response: 0 });
  await no.servers.link(ACME, 12);
  assert.equal(no.next, undefined, 'Cancel notes nothing');
});

// ── the strip ───────────────────────────────────────────────────────────────

test('the strip: above the cloud view while the gate is up, gone when it comes down; click opens the chooser', async (t) => {
  const s = shell(t);
  s.win.contentView.addChildView({ id: 'cloud' });
  s.servers.gate(true);
  const strip = s.win.children.at(-1);
  assert.equal(strip.visible, true);
  assert.deepEqual(strip.bounds, { x: 320, y: 662, width: 360, height: 28 });
  s.win.contentView.addChildView({ id: 'rebuilt cloud view' });
  s.servers.gate(true);
  assert.equal(s.win.children.at(-1), strip, 'back on top');
  strip.webContents.emit('will-navigate', { preventDefault() {} }, `${serverchoose.ASK}?open=1`);
  await later();
  assert.equal(s.windows.length, 1);
  s.servers.gate(false);
  assert.equal(strip.visible, false);
});

test('Back: top left over the sign-in, and it puts the page underneath in front', async (t) => {
  const s = shell(t);
  s.win.contentView.addChildView({ id: 'cloud' });
  s.servers.gate(true);
  const [, back, strip] = s.win.children;
  assert.deepEqual([back.bounds.x, back.bounds.y, back.visible], [serverchoose.BACK.left, serverchoose.BACK.top, true]);
  back.webContents.emit('will-navigate', { preventDefault() {} }, `${serverchoose.ASK}?personal=1`);
  assert.deepEqual(back.webContents.openHandler({ url: `${serverchoose.ASK}?personal=1` }), { action: 'deny' });
  await later();
  assert.equal(s.home, 2);
  // Signed in with no workspace yet: Back alone.
  s.servers.gate('back');
  assert.deepEqual([back.visible, strip.visible], [true, false]);
  s.servers.gate(false);
  assert.deepEqual([back.visible, strip.visible], [false, false]);
});

test('the strip: Cmd- or middle-click (a new-window request) opens the chooser too, and no window', (t) => {
  const s = shell(t);
  s.servers.gate(true);
  const strip = s.win.children.at(-1);
  assert.deepEqual(strip.webContents.openHandler({ url: `${serverchoose.ASK}?open=1` }), { action: 'deny' });
  assert.equal(s.windows.length, 1, 'the chooser');
  assert.deepEqual(strip.webContents.openHandler({ url: 'https://evil.example/' }), { action: 'deny' });
  assert.equal(s.windows.length, 1);
});

// ── the New workspace page the change was asked from ─────────────────────────

const PAGE_AFTER = '/workspaces/new?kind=team&name=Acme%20%26%20Sons';

test('asked with a workspace name: the confirmed change reopens that page, once', async (t) => {
  const s = shell(t);
  assert.deepEqual(s.servers.choose({ workspaceName: ' Acme & Sons ' }), { ok: true });
  assert.equal(server.takeResume(s.dir), null, 'nothing is kept before the confirm');
  for (const where of [`https://${fresh()}`, ACME]) { // a new server, and one used before
    s.windows.at(-1).close();
    s.servers.choose({ workspaceName: ' Acme & Sons ' });
    await go(s, { where: 'own', server: where });
    assert.equal(server.readStore(s.dir).origin, where);
    assert.equal(server.takeResume(s.dir), PAGE_AFTER, where);
    assert.equal(server.takeResume(s.dir), null, 'an ordinary later launch');
  }
  assert.equal(s.relaunched.length, 2);
});

test('canceled, failed or closed: no page is kept, and the next change does not bring it back', async (t) => {
  for (const opts of [{ response: 0 }, { version: 'down' }]) {
    const s = shell(t, opts);
    s.servers.choose({ workspaceName: 'Acme' });
    await go(s, { where: 'own', server: `https://${fresh()}` });
    assert.equal(server.takeResume(s.dir), null);
    assert.equal(s.relaunched.length, 0);
  }
  const s = shell(t);
  s.servers.choose({ workspaceName: 'Acme' });
  s.windows.at(-1).close();
  s.servers.choose();
  await go(s, { where: 'own', server: `https://${fresh()}` });
  assert.equal(s.relaunched.length, 1);
  assert.equal(server.takeResume(s.dir), null);
});

test('what is not a workspace name opens no chooser; blank and absent do', (t) => {
  const s = shell(t);
  for (const workspaceName of [7, null, {}, 'x'.repeat(121), 'a\nb', '\ud800']) {
    assert.deepEqual(s.servers.choose({ workspaceName }), { ok: false, error: 'That is not a workspace name.' });
  }
  assert.equal(s.windows.length, 0);
  for (const args of [undefined, {}, { workspaceName: undefined }, { workspaceName: '' }, { workspaceName: '🦊'.repeat(120) }]) {
    assert.deepEqual(s.servers.choose(args), { ok: true });
    s.windows.at(-1).close();
  }
});

// ── where it is wired ───────────────────────────────────────────────────────

test('the app menu has "Change server…" on every platform', () => {
  for (const platform of ['darwin', 'win32', 'linux']) {
    let opened = 0;
    const item = menus.appSubmenu({ chooseServer: () => { opened += 1; } }, platform).submenu.find((i) => i.label === 'Change server…');
    item.click();
    assert.equal(opened, 1, platform);
  }
});

// The one join this suite cannot drive: main.js only routes a link once Electron is ready and
// has drawn a window (open-url and second-instance call showWindow first), and the shell is
// built from main.js's own state. Both halves are driven above and in deeplink_install.test.js;
// this pins the join, and that a rejected link is logged rather than left unhandled.
test('main.js: a connect link goes to the shell, not through the sign-in gate; the strip follows the gate', () => {
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.match(main, /connect: \(raw, workspace\) => \{ servers\.link\(raw, workspace\)\.catch\(\(e\) => forwardLog\(/);
  assert.match(main, /onGate: \(up, cloud\) => servers\.gate\(up, cloud\),/);
  assert.match(main, /relaunch: \(\) => \{ deepLinks\.dropHeld\(\); app\.relaunch/);
  assert.match(main, /backend\.loadUi\(ctx, \{ path: server\.takeResume\(BASE_DIR\) \}\)/);
  assert.match(main, /createWindow\(\);\n\s+deepLinks\.ready\(\);/);
});
