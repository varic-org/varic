// The app opens where the person left it: the server's side when that was in front last, this
// computer's otherwise; and a server's "Open in the app" link lands on that server's side.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const front = require('../lib/front');
const workspaces = require('../lib/workspaces');
const { HOSTED, json, rig, tick } = require('./cloudview_kit');

const LOCAL_SIDE = { cloud: false, workspace: null };
const CLOUD_SIDE = { cloud: true, workspace: null };
const settle = async () => { for (let i = 0; i < 5; i += 1) await tick(); };
const at = async (view, url) => { view.webContents.url = url; view.webContents.handlers['did-navigate-in-page']({}, url, true); await settle(); };

async function app(over) {
  const r = await rig(over);
  return { ...r, teams: workspaces.install(r.ctx, r.ipcMain, { cloud: r.cloud }), last: () => front.read(r.ctx.appDir) };
}

test('the record: local unless it says cloud, and junk is local', () => {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'front-')), 'new');
  assert.deepEqual(front.read(dir), LOCAL_SIDE);
  front.write(dir, { cloud: true, workspace: 7 });
  assert.deepEqual(front.read(dir), { cloud: true, workspace: 7 });
  front.write(dir, { cloud: false, workspace: 7 });
  assert.deepEqual(front.read(dir), LOCAL_SIDE);
  for (const junk of ['{', 'null', '[]', '{"cloud":"yes","workspace":"7"}']) {
    fs.writeFileSync(path.join(dir, front.FILE), junk);
    assert.deepEqual(front.read(dir), LOCAL_SIDE, junk);
  }
});

test('in the cloud when the app quit: the next launch opens there; back on this computer: here', async () => {
  const a = await app();
  assert.equal(a.teams.reopen(), null, 'a first launch is this computer\'s');
  a.cloud.open('/devtools');
  await at(a.views[0], `${HOSTED}/devtools`);
  assert.deepEqual(a.last(), CLOUD_SIDE);

  const next = await app({ appDir: a.ctx.appDir });
  await next.teams.reopen();
  assert.match(next.views[0].webContents.loaded[0], new RegExp(`^${HOSTED}/devtools\\b`));

  await at(next.views[0], `${HOSTED}/this-computer`);
  assert.deepEqual(next.last(), LOCAL_SIDE);
  assert.equal((await app({ appDir: a.ctx.appDir })).teams.reopen(), null);
});

test('a kept page brought back in place counts too', async () => {
  const a = await app();
  a.cloud.open('/devtools');
  await at(a.views[0], `${HOSTED}/devtools`);
  await at(a.views[0], `${HOSTED}/this-computer`);
  a.views[0].webContents.url = `${HOSTED}/devtools`;
  a.cloud.open('/devtools');
  assert.deepEqual(a.last(), CLOUD_SIDE);
});

test('the sign-in alone is not being in the cloud; signing out is this computer\'s', async () => {
  const a = await app();
  a.cloud.open('/login');
  await at(a.views[0], `${HOSTED}/login`);
  assert.deepEqual(a.last(), LOCAL_SIDE);
  await at(a.views[0], `${HOSTED}/devtools`);
  assert.deepEqual(a.last(), CLOUD_SIDE);
  await a.cloud.signOut();
  assert.deepEqual(a.last(), LOCAL_SIDE);
});

test('a link\'s workspace is made active first; one the account is not in still opens the server', async () => {
  for (const status of [200, 404]) {
    const a = await app();
    a.jar.answer = async (url) => (url.includes('/activate/') ? json(status, {}) : json(200, {}));
    assert.deepEqual(await a.teams.land(12), { ok: true });
    assert.ok(a.fetched.some(([url]) => url === `${HOSTED}/api/devtools/workspaces/12/activate/`));
    assert.match(a.views[0].webContents.loaded[0], new RegExp(`^${HOSTED}/devtools\\b`));
    assert.equal((await a.teams.team()).invited, status === 200, 'only a workspace that is theirs says they were invited');
  }
});

test('a link naming a workspace is an invited person\'s: an account there, signed in here or not', async () => {
  const a = await app();
  a.jar.answer = async () => json(401, {});
  await a.teams.land(null);
  const said = async () => { const t = await a.teams.team(); return [t.ever, t.invited]; };
  assert.deepEqual(await said(), [false, false], 'a link to the server alone says nothing of them');
  await a.teams.land(12);
  assert.deepEqual(await said(), [true, true]);
});

test('a workspace noted for the next launch is opened by it', async () => {
  const a = await app();
  front.write(a.ctx.appDir, { cloud: true, workspace: 12 });
  await a.teams.reopen();
  assert.ok(a.fetched.some(([url]) => url.endsWith('/workspaces/12/activate/')));
});
