// THE MAIN WINDOW STAYS ON THE APP'S OWN PAGE (lib/mainlock.js). preload.js gives `window.varic`
// to whatever document loads in that window, so a link in a chat answer that took the window
// to another site handed that site the whole bridge. A page may now only go to the app's own
// origin; a link anywhere else opens in the user's browser (https) or does nothing, and no
// page opens a window.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const mainlock = require('../lib/mainlock');
const { createWindow } = require('../lib/window');
const { pageUrl } = require('../lib/backend/page');

const LOCAL = 'http://127.0.0.1:5000';
const EVIL = 'https://evil.example/steal?x=1';

function lock(runtime = { baseUrl: LOCAL }) {
  const opened = [];
  const handlers = {};
  const wc = { on: (name, fn) => { handlers[name] = fn; }, setWindowOpenHandler: (fn) => { handlers.open = fn; } };
  const ctx = { runtime, shell: { openExternal: async (url) => { opened.push(url); } } };
  mainlock.install(ctx, wc);
  const event = (extra = {}) => ({ prevented: false, preventDefault() { this.prevented = true; }, ...extra });
  return {
    ctx, opened, handlers,
    // What Electron emits, with its own argument order.
    navigate: (url) => { const e = event({ url }); handlers['will-navigate'](e, url); return e.prevented; },
    redirect: (url, isMainFrame = true) => { const e = event({ url, isMainFrame }); handlers['will-redirect'](e, url, false, isMainFrame); return e.prevented; },
    frame: (url, isMainFrame = false) => { const e = event({ url, isMainFrame }); handlers['will-frame-navigate'](e); return e.prevented; },
    open: (url) => handlers.open({ url }),
  };
}
const settled = () => new Promise((resolve) => setImmediate(resolve));

test('the app\'s own origin is allowed', () => {
  const { navigate, redirect, opened } = lock();
  for (const url of [`${LOCAL}/`, `${LOCAL}/devtools?project_id=3&tab=chat`, `${LOCAL}/login?next=%2Fdevtools`]) {
    assert.equal(navigate(url), false, url);
    assert.equal(redirect(url), false, url);
  }
  assert.deepEqual(opened, []);
});

test('a link to another site is stopped, and opens in the browser instead', async () => {
  const { navigate, opened } = lock();
  assert.equal(navigate(EVIL), true);
  await settled();
  assert.deepEqual(opened, [EVIL]);
});

test('a redirect to another site is stopped the same way', async () => {
  const { redirect, opened } = lock();
  assert.equal(redirect(EVIL), true);
  await settled();
  assert.deepEqual(opened, [EVIL]);
});

test('anything that is not https is dropped: stopped, and nothing is launched', async () => {
  const { navigate, redirect, open, opened } = lock();
  const dropped = [
    'http://evil.example/', 'http://127.0.0.1:5001/', 'http://localhost:5000/', 'file:///etc/passwd', 'varic://open?project_id=3',
    'javascript:alert(1)', 'data:text/html,<script>', 'blob:http://127.0.0.1:5000/6f1c', 'http://127.0.0.1:5000@evil.example/', 'not a url',
  ];
  for (const url of dropped) {
    assert.equal(navigate(url), true, url);
    assert.equal(redirect(url), true, url);
    assert.deepEqual(open(url), { action: 'deny' }, url);
  }
  await settled();
  assert.deepEqual(opened, []);
});

test('no page opens a window: an https one goes to the browser, the app\'s own is not opened twice', async () => {
  const { open, opened } = lock();
  assert.deepEqual(open('https://github.com/acme/app/pull/7'), { action: 'deny' });
  assert.deepEqual(open(`${LOCAL}/desktop/extension.html`), { action: 'deny' });
  assert.deepEqual(open('about:blank'), { action: 'deny' });
  await settled();
  assert.deepEqual(opened, ['https://github.com/acme/app/pull/7']);
});

test('a frame inside the page may hold the app\'s own content and nothing from elsewhere', async () => {
  const { frame, redirect, opened } = lock();
  for (const url of [`${LOCAL}/api/devtools/files/3`, 'about:blank', 'about:srcdoc', 'blob:http://127.0.0.1:5000/6f1c']) assert.equal(frame(url), false, url);
  for (const url of [EVIL, 'http://evil.example/', 'data:text/html,<script>', 'blob:https://evil.example/6f1c', 'file:///etc/passwd']) {
    assert.equal(frame(url), true, url);
    assert.equal(redirect(url, false), true, url);
  }
  await settled();
  assert.deepEqual(opened, [], 'a frame is not a link the user followed: nothing is launched for it');
  // The main frame is will-navigate's; it is not answered twice.
  assert.equal(frame(EVIL, true), false);
});

test('no local server, no own page: the window goes nowhere by itself', async () => {
  const { navigate, opened, ctx } = lock({ baseUrl: null });
  assert.equal(navigate(`${LOCAL}/`), true);
  // Read on every navigation: the port a restart came back on is the one that counts.
  ctx.runtime = { baseUrl: 'http://127.0.0.1:5001' };
  assert.equal(navigate('http://127.0.0.1:5001/devtools'), false);
  assert.equal(navigate(`${LOCAL}/`), true);
  await settled();
  assert.deepEqual(opened, []);
});

// will-navigate is not emitted for a loadURL the shell makes, so the shell's own pages (the
// starting page, a failure sentence, the gate's blank) never meet the lock. will-redirect IS
// emitted for them, and what the local server redirects to is its own origin.
test('the shell\'s own loads still pass', () => {
  const { redirect, handlers } = lock();
  assert.equal(redirect(`${LOCAL}/devtools/projects`), false);
  assert.deepEqual(Object.keys(handlers).sort(), ['open', 'will-frame-navigate', 'will-navigate', 'will-redirect']);
  assert.ok(pageUrl('', { starting: true }).startsWith('data:text/html'));
  // Every place the shell navigates the main window is a loadURL (never a page-side navigation).
  const lib = path.join(__dirname, '..', 'lib');
  for (const file of ['backend/django.js', 'cloudview.js', 'webui.js']) {
    assert.match(fs.readFileSync(path.join(lib, file), 'utf8'), /\.loadURL\(/, file);
  }
});

test('the lock is on the main window from the moment it is built', () => {
  const seen = { on: [], open: 0 };
  class FakeWindow {
    constructor() {
      this.webContents = {
        openDevTools: () => {}, insertCSS: () => Promise.resolve(),
        on: (name) => { seen.on.push(name); }, setWindowOpenHandler: () => { seen.open += 1; },
      };
    }

    on() {}
  }
  createWindow({ appRoot: path.join(__dirname, '..'), packaged: true, BrowserWindow: FakeWindow, runtime: { baseUrl: LOCAL }, shell: {} },
    { isQuitting: () => false, onReady: () => {} });
  for (const name of ['will-navigate', 'will-redirect', 'will-frame-navigate']) assert.ok(seen.on.includes(name), name);
  assert.equal(seen.open, 1);
});

test('Electron-free', () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/mainlock'), 'utf8')));
});
