// The team server's sign-in as the shell knows it (lib/cloudgate.js), and the switcher's team
// list and open (lib/workspaces.js). This computer's own workspaces need no sign-in at all.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const cloudgate = require('../lib/cloudgate');
const workspaces = require('../lib/workspaces');
const { HOSTED, PAGE, json, rig, tick } = require('./cloudview_kit');

const signedOut = async () => json(401, {});
const refused = async () => { throw new Error('ECONNREFUSED'); };
const ME = { id: 7, username: 'ada', email: 'ada@example.com', token: 'SECRET' };
const ROWS = [
  { id: 3, name: 'Old', slug: 'old', status: 'active', is_active: false },
  { id: 5, name: 'Analytical Engines', slug: 'ae', status: 'active', is_active: true, secret: 'SECRET' },
  { id: 9, name: 'Pending', slug: 'p', status: 'invited', is_active: false },
  { id: 'x', name: 'Bad id', status: 'active' },
];
const team = (over = {}) => ({ async answer(url) { return url.endsWith('/me/') ? json(200, ME) : json(200, ROWS); }, ...over });

async function app(over) {
  const r = await rig(over);
  workspaces.install(r.ctx, r.ipcMain, { cloud: r.cloud });
  return r;
}

test('the flag is one boolean in the server\'s profile dir; a sign-out keeps it', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cloudgate-flag-'));
  assert.equal(cloudgate.everSignedIn(dir), false);
  cloudgate.remember(dir);
  cloudgate.remember(dir);
  assert.equal(cloudgate.everSignedIn(dir), true);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, cloudgate.FLAG_FILE), 'utf8')), { signedIn: true });
});

test('me(): in, out (401, 403) or unreachable — never a guess', async () => {
  const { cloud, jar } = await rig();
  jar.answer = async () => json(200, ME);
  assert.equal((await cloud.server.me()).state, 'in');
  for (const status of [401, 403]) {
    jar.answer = async () => json(status, {});
    assert.equal((await cloud.server.me()).state, 'out', String(status));
  }
  for (const answer of [refused, async () => json(500, {}), async () => ({ ...json(200, null), json: async () => { throw new Error('html'); } })]) {
    jar.answer = answer;
    assert.equal((await cloud.server.me()).state, 'unreachable');
  }
});

test('team-workspaces: the host, the email and the joined workspaces, and nothing else', async () => {
  const { channels, page, jar, ctx } = await app();
  jar.answer = team().answer;
  const list = await channels['team-workspaces'](page);
  assert.deepEqual(list, {
    origin: HOSTED, host: 'uat.varic.ai', locked: false, state: 'in', ever: true, invited: false, email: 'ada@example.com',
    workspaces: [
      { id: 3, name: 'Old', slug: 'old', active: false, invited: false },
      { id: 5, name: 'Analytical Engines', slug: 'ae', active: true, invited: false },
      { id: 9, name: 'Pending', slug: 'p', active: false, invited: true },
    ],
  });
  assert.ok(!JSON.stringify(list).includes('SECRET'));
  assert.equal(cloudgate.everSignedIn(ctx.appDir), true, 'a sign-in seen is remembered');
});

test('team-workspaces signed out or offline: the state, no rows; `ever` says if there was a team', async () => {
  const { channels, page, jar, ctx } = await app();
  jar.answer = signedOut;
  assert.deepEqual(await channels['team-workspaces'](page), { origin: HOSTED, host: 'uat.varic.ai', locked: false, state: 'out', ever: false, invited: false, email: '', workspaces: [] });
  cloudgate.remember(ctx.appDir);
  jar.answer = refused;
  const offline = await channels['team-workspaces'](page);
  assert.deepEqual([offline.state, offline.ever, offline.workspaces], ['unreachable', true, []]);
});

test('no server chosen: state none, and nothing is asked', async () => {
  const { channels, page, fetched } = await app({ apiUrl: 'http://varic.acme.com' });
  assert.deepEqual(await channels['team-workspaces'](page), { origin: null, host: '', locked: false, state: 'none', ever: false, email: '', workspaces: [] });
  assert.deepEqual(fetched, []);
});

test('a server fixed by IT is locked, its address usable or not', async () => {
  for (const apiUrl of [HOSTED, null]) {
    const { channels, page } = await app({ apiUrl, server: { locked: true } });
    assert.equal((await channels['team-workspaces'](page)).locked, true, String(apiUrl));
  }
});

test('open-team-workspace: made active on the server first, then its page is shown', async () => {
  const { channels, page, fetched, views } = await app();
  const res = await channels['open-team-workspace'](page, { id: 5 });
  assert.deepEqual(res, { ok: true });
  const activate = fetched.find(([url, opts]) => opts.method === 'POST');
  assert.equal(activate[0], `${HOSTED}/api/devtools/workspaces/5/activate/`);
  assert.equal(activate[1].headers['X-CSRFToken'], 'CSRF');
  assert.equal(views.length, 1);
  assert.match(views[0].webContents.loaded.at(-1), /^https:\/\/uat\.varic\.ai\/devtools/);
});

test('open-team-workspace: a refusal or no server is a sentence and no page', async () => {
  const { channels, page, jar, views } = await app();
  jar.answer = async (url, opts) => (opts && opts.method === 'POST' ? json(403, {}) : json(200, ME));
  assert.deepEqual(await channels['open-team-workspace'](page, { id: 5 }), { ok: false, error: 'Your Varic server would not open that workspace.' });
  jar.answer = async (url, opts) => { if (opts && opts.method === 'POST') throw new Error('down'); return json(200, ME); };
  assert.deepEqual(await channels['open-team-workspace'](page, { id: 5 }), { ok: false, error: cloudgate.UNREACHABLE });
  for (const id of [0, -1, 1.5, '5', null]) {
    assert.deepEqual(await channels['open-team-workspace'](page, { id }), { ok: false, error: 'That is not a workspace.' }, String(id));
  }
  assert.equal(views.length, 0);
});

test('signed out, open-team-workspace shows the team page\'s own sign-in', async () => {
  const { channels, page, jar, views, fetched, gates } = await app();
  jar.answer = signedOut;
  const opened = channels['open-team-workspace'](page, { id: 5 });
  await tick(); await tick();
  views[0].webContents.url = `${HOSTED}/login`;
  views[0].webContents.handlers['did-navigate']({}, `${HOSTED}/login`);
  assert.equal(fetched.some(([, opts]) => opts.method === 'POST'), false);
  assert.ok(gates.includes(true), 'the sign-in strip is up');
  void opened;
});

test('only the main window\'s own page may list, open or sign out', async () => {
  const { channels, views, cloud, jar } = await app();
  cloud.open(PAGE);
  for (const who of [{ sender: views[0].webContents }, { sender: {} }, {}, undefined]) {
    assert.deepEqual(await channels['cloud-sign-out'](who), { ok: false, error: 'Not allowed.' });
    assert.equal(await channels['team-workspaces'](who), null);
    assert.deepEqual(await channels['open-team-workspace'](who, { id: 5 }), { ok: false, error: 'Not allowed.' });
  }
  assert.equal(jar.cleared, 0);
});

test('sign out: the server is told, the partition emptied, this computer\'s page in front', async () => {
  const { channels, page, cloud, jar, fetched, views, ctx } = await app();
  cloud.open(PAGE);
  cloudgate.remember(ctx.appDir);
  assert.deepEqual(await channels['cloud-sign-out'](page), { ok: true });
  assert.ok(fetched.some(([url, opts]) => url === `${HOSTED}/api/devtools/logout/` && opts.method === 'POST'));
  assert.equal(jar.cleared, 1);
  assert.equal(cloud.contents(), null);
  assert.equal(views[0].visible, false);
  assert.equal(cloudgate.everSignedIn(ctx.appDir), true, 'still has a team');
  jar.answer = refused;
  assert.deepEqual(await channels['cloud-sign-out'](page), { ok: true }, 'offline still forgets the cookie');
  assert.equal(jar.cleared, 2);
});

test('Electron-free', () => {
  for (const f of ['../lib/cloudgate', '../lib/workspaces']) assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve(f), 'utf8')), f);
});
