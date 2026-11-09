// WHO MAY ASK (lib/sender.js). The channels that act on the hosted account answer the app's
// own page and nothing else — and "the main window's webContents" is not that: the same
// object is the sender whatever document the window has been taken to, and for every iframe
// inside it. So an ask is taken only from the main window's MAIN frame while the document in
// it is one the local server served.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');

const sender = require('../lib/sender');
const cloudwrite = require('../lib/cloudwrite');
const { LOCAL, PAGE, json, rig, asPage } = require('./cloudview_kit');

const DELETE = { action: 'delete', id: 3 };
const NOT_ALLOWED = { ok: false, error: 'Not allowed.' };

async function app(over) {
  const r = await rig(over);
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  r.jar.answer = async () => json(200, []);
  // Every cloud channel, asked by `who`; what each answers when it will not.
  r.askAll = async (who) => ({
    projects: await r.channels['cloud-projects'](who),
    open: await r.channels['open-cloud'](who, { path: PAGE }),
    account: await r.channels['cloud-account'](who),
    write: await r.channels['cloud-project-write'](who, DELETE),
    signOut: await r.channels['cloud-sign-out'](who),
  });
  return r;
}
const REFUSED = { projects: { signedIn: false, projects: [] }, open: NOT_ALLOWED, account: null, write: NOT_ALLOWED, signOut: NOT_ALLOWED };
// Nothing was asked of the hosted server, nothing shown, nobody signed out.
function untouched(r) {
  assert.deepEqual(r.fetched, []);
  assert.equal(r.views.length, 0);
  assert.equal(r.jar.cleared, 0);
  assert.equal(r.cloud.admitted(), true);
}

test('the app\'s own page is the local server the shell started, and nothing else', () => {
  const ctx = { runtime: { baseUrl: 'http://127.0.0.1:5000' } };
  assert.equal(sender.appOrigin(ctx), 'http://127.0.0.1:5000');
  for (const url of ['http://127.0.0.1:5000/', 'http://127.0.0.1:5000/devtools?project_id=3#x']) assert.equal(sender.isAppPage(ctx, url), true, url);
  const foreign = [
    'https://evil.example/', 'http://127.0.0.1:5001/', 'http://localhost:5000/', 'https://127.0.0.1:5000/',
    'http://127.0.0.1:5000.evil.example/', 'http://127.0.0.1:5000@evil.example/', 'blob:http://127.0.0.1:5000/6f1c',
    'data:text/html,<p>x', 'about:blank', 'file:///etc/passwd', '', null, undefined,
  ];
  for (const url of foreign) assert.equal(sender.isAppPage(ctx, url), false, String(url));
  // No server, no own page: read on every ask, so a stopped server admits nobody.
  for (const runtime of [{ baseUrl: null }, {}, undefined]) {
    assert.equal(sender.appOrigin({ runtime }), null);
    assert.equal(sender.isAppPage({ runtime }, 'http://127.0.0.1:5000/'), false);
  }
});

test('the real page is answered', async () => {
  const r = await app();
  const said = await r.askAll(r.page);
  assert.deepEqual(said.projects, { signedIn: true, projects: [] });
  assert.deepEqual(said.open, { ok: true });
  assert.deepEqual(said.write, { ok: true });
  assert.deepEqual(said.signOut, { ok: true });
});

test('the main window taken to another site is refused: no channel answers it, and nothing is sent', async () => {
  for (const url of ['https://evil.example/steal', 'http://127.0.0.1:5001/', 'data:text/html,<script>', 'blob:http://127.0.0.1:5000/6f1c']) {
    const r = await app();
    r.ctx.win.webContents.url = url; // the SAME webContents, another document
    assert.deepEqual(await r.askAll(asPage(r.ctx.win.webContents)), REFUSED, url);
    untouched(r);
  }
});

test('a frame inside the page is refused, cross-origin or not', async () => {
  const r = await app();
  const wc = r.ctx.win.webContents;
  for (const frameUrl of ['https://evil.example/ad', `${LOCAL}/devtools/projects`]) {
    assert.deepEqual(await r.askAll({ sender: wc, senderFrame: { url: frameUrl } }), REFUSED, frameUrl);
  }
  // A frame that is gone by the time the ask arrives is nobody.
  assert.deepEqual(await r.askAll({ sender: wc, senderFrame: null }), REFUSED);
  assert.deepEqual(await r.askAll({ sender: wc }), REFUSED);
  untouched(r);
});

test('the local server stopped: the page that is still on screen is refused until there is one again', async () => {
  const r = await app();
  r.ctx.runtime = { baseUrl: null };
  assert.deepEqual(await r.askAll(r.page), REFUSED);
  untouched(r);
  r.ctx.runtime = { baseUrl: LOCAL };
  assert.deepEqual((await r.askAll(r.page)).write, { ok: true });
});

test('every channel that acts on the hosted account asks lib/sender.js, and none keeps its own rule', () => {
  for (const file of ['../lib/cloudview', '../lib/cloudread', '../lib/cloudwrite']) {
    const src = fs.readFileSync(require.resolve(file), 'utf8');
    assert.match(src, /fromAppPage\(ctx\)/, file);
    assert.doesNotMatch(src, /event\.sender ===/, file);
  }
});

test('Electron-free', () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/sender'), 'utf8')));
});
