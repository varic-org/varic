// The window's preload path, and what a close means.
//
// THE ONE THAT CANNOT BE READ FOR: `preload` used to be path.join(__dirname,
// 'preload.js') inside main.js, where __dirname is apps/desktop. The split moved the
// expression into lib/, one directory down, where the same line resolves to
// apps/desktop/lib/preload.js — a file that does not exist. Electron does not error on
// a missing preload: the window opens, the SPA renders, and every window.varic.* call
// is silently undefined. There is no build failure and no other test that would notice,
// so this asserts the resolved path EXISTS on disk rather than that it looks right.
//
// Run: npm test --prefix apps/desktop

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const { createWindow, windowOptions } = require('../lib/window');

const APP_ROOT = path.join(__dirname, '..');

class FakeWindow {
  constructor(options) {
    this.options = options;
    this.handlers = {};
    this.hidden = false;
    this.devtools = null;
    this.webContents = {
      openDevTools: (o) => { this.devtools = o; },
      on: () => {},
      insertCSS: () => Promise.resolve(),
      setWindowOpenHandler: (fn) => { this.openHandler = fn; },
    };
  }

  on(event, fn) { this.handlers[event] = fn; }

  hide() { this.hidden = true; }
}

const ctx = (over = {}) => ({
  appRoot: APP_ROOT,
  packaged: false,
  BrowserWindow: FakeWindow,
  ...over,
});

const build = (over = {}, opts = {}) => {
  let readied = 0;
  const win = createWindow(ctx(over), {
    isQuitting: opts.isQuitting || (() => false),
    onReady: () => { readied += 1; },
  });
  return { win, readied: () => readied };
};

test('the preload path resolves to a file that actually exists', () => {
  const preload = windowOptions(ctx()).webPreferences.preload;
  assert.ok(path.isAbsolute(preload), `preload is not absolute: ${preload}`);
  assert.ok(
    fs.existsSync(preload),
    `preload resolves to a file that does not exist: ${preload} — every window.varic.* `
      + 'call in the renderer would be undefined, with no error anywhere.',
  );
  assert.equal(preload, path.join(APP_ROOT, 'preload.js'));
});

test('the preload path comes from ctx.appRoot, not from this module’s location', () => {
  // Point appRoot somewhere else: if the module ever goes back to counting '..' from
  // its own __dirname, this stays pinned to apps/desktop and the test fails.
  const preload = windowOptions(ctx({ appRoot: '/somewhere/else' })).webPreferences.preload;
  assert.equal(preload, path.join('/somewhere/else', 'preload.js'));
});

test('context isolation stays on', () => {
  assert.equal(windowOptions(ctx()).webPreferences.contextIsolation, true);
});

test('the window is built with the preload and context isolation, and nothing else', () => {
  assert.deepEqual(Object.keys(windowOptions(ctx()).webPreferences), ['preload', 'contextIsolation']);
});

test('closing hides the window instead of closing it — the tray keeps running', () => {
  const { win } = build();
  let prevented = false;
  win.handlers.close({ preventDefault: () => { prevented = true; } });
  assert.equal(prevented, true, 'the close was allowed through — the app would exit');
  assert.equal(win.hidden, true);
});

test('a REAL quit lets the window close', () => {
  const { win } = build({}, { isQuitting: () => true });
  let prevented = false;
  win.handlers.close({ preventDefault: () => { prevented = true; } });
  assert.equal(prevented, false, 'quitting would hang on a window that refuses to close');
  assert.equal(win.hidden, false);
});

test('isQuitting is read at close time, never captured at construction', () => {
  // The flag flips long after createWindow. A boolean passed by value would freeze
  // `false` here and make every quit hang.
  let quitting = false;
  const win = createWindow(ctx(), { isQuitting: () => quitting, onReady: () => {} });
  quitting = true;
  let prevented = false;
  win.handlers.close({ preventDefault: () => { prevented = true; } });
  assert.equal(prevented, false);
});

test('devtools open in dev and stay shut when packaged', () => {
  assert.deepEqual(build().win.devtools, { mode: 'detach' });
  assert.equal(build({ packaged: true }).win.devtools, null);
});

test('the caller is handed the window, and told when to start services', () => {
  const { win, readied } = build();
  assert.ok(win instanceof FakeWindow, 'main.js has nothing to assign to `win`');
  assert.equal(readied(), 1);
});

test('a link that opens a new tab goes to the browser, never an app window', async () => {
  const opened = [];
  const { win } = build({ shell: { openExternal: async (u) => { opened.push(u); } } });
  assert.deepEqual(win.openHandler({ url: 'https://auth.openai.com/codex/device' }), { action: 'deny' });
  assert.deepEqual(win.openHandler({ url: 'file:///etc/passwd' }), { action: 'deny' });
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(opened, ['https://auth.openai.com/codex/device']);
});

// A server deployed while Varic is open is seen when the person comes back to the window
// (lib/updates.js `shellUpdateOnFocus`, which throttles it).
test('focusing the window checks for an update again', (t) => {
  const updates = require('../lib/updates');
  const seen = [];
  t.mock.method(updates, 'shellUpdateOnFocus', (c) => { seen.push(c); });
  const c = ctx();
  const win = createWindow(c, { isQuitting: () => false, onReady: () => {} });
  win.handlers.focus();
  assert.deepEqual(seen, [c]);
});
