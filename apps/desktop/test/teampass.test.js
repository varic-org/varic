// The team passes (lib/teampass.js): the shell mints a member pass for every hosted workspace
// the person is in with the hosted sign-in and hands them to the local backend with the host
// token, naming the active one, so each workspace's local work can spend its own team's key
// through the hosted proxy without ever seeing it.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const cloudgate = require('../lib/cloudgate');
const teampass = require('../lib/teampass');
const { LOCAL, TOKEN, ACME, BETA, signedIn, pass, res, harness } = require('./teampass_kit');

test('signed in: mints the active workspace\'s pass and pushes it with the host token', async () => {
  const h = harness();
  await h.tp.refresh();
  assert.deepEqual(h.hosted, ['POST /api/devtools/workspaces/7/team-pass/']);
  assert.equal(h.pushes.length, 1);
  const [push] = h.pushes;
  assert.equal(push.url, `${LOCAL}/api/devtools/host/team-pass/`);
  assert.equal(push.method, 'POST');
  assert.equal(push.headers['X-Varic-Host-Token'], 'HOST');
  assert.deepEqual(push.body.workspace, ACME);
  assert.equal(push.body.pass.token, TOKEN);
  assert.equal(push.body.reason, '');
});

test('the token goes to the local backend and nowhere else: no log, no file', async () => {
  const h = harness();
  await h.tp.refresh();
  h.pushAnswer = () => new Error('ECONNREFUSED');
  await h.tp.serverStatus('up');
  assert.ok(!JSON.stringify(h.logs).includes('SECRET'));
  for (const name of fs.readdirSync(h.appDir)) {
    assert.ok(!fs.readFileSync(path.join(h.appDir, name), 'utf8').includes('SECRET'), name);
  }
  assert.deepEqual(cloudgate.lastWorkspace(h.appDir), ACME, 'the workspace is remembered, for offline');
  assert.equal(Object.keys(h.tp).includes('current'), false, 'nothing hands the pass out');
});

test('offline: pushes no pass, the reason, and the last workspace', async () => {
  const h = harness();
  cloudgate.remember(h.appDir, true, ACME);
  h.ws = { signedIn: false, error: cloudgate.UNREACHABLE };
  await h.tp.refresh();
  assert.deepEqual(h.hosted, []);
  assert.deepEqual(h.pushes.map((p) => p.body), [{ workspace: ACME, pass: null, reason: 'offline', others: [] }]);
  assert.ok(h.timers.some((t) => t.ms <= 5 * 60e3), 'tries again soon');
});

test('offline, the retry timer fires and mints once the server answers again (no crash)', async () => {
  const h = harness();
  cloudgate.remember(h.appDir, true, ACME);
  h.ws = { signedIn: false, error: cloudgate.UNREACHABLE };
  await h.tp.refresh();
  h.ws = signedIn(ACME);
  await h.fire();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(h.hosted, ['POST /api/devtools/workspaces/7/team-pass/']);
  assert.equal(h.pushes.at(-1).body.pass.token, TOKEN);
});

test('the hourly timer refreshes the pass: one near its end is minted again', async () => {
  const h = harness();
  h.mint = (ws) => res(201, pass(ws, 1));
  await h.tp.refresh();
  await h.fire();
  await new Promise((r) => setImmediate(r));
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
});

test('a mint the server cannot be reached for is offline too; a 403 is not_member', async () => {
  const h = harness({ send: async () => { throw new Error('net::ERR'); } });
  await h.tp.refresh();
  assert.deepEqual(h.pushes.at(-1).body, { workspace: ACME, pass: null, reason: 'offline', others: [] });
  const g = harness();
  g.mint = () => res(403, { detail: 'no' });
  await g.tp.refresh();
  assert.deepEqual(g.pushes.at(-1).body, { workspace: ACME, pass: null, reason: 'not_member', others: [] });
});

test('a pass with time left is not minted again; a workspace left is revoked, then the new one minted', async () => {
  const h = harness();
  await h.tp.refresh();
  await h.tp.refresh();
  assert.deepEqual(h.hosted, ['POST /api/devtools/workspaces/7/team-pass/'], 'one mint');
  assert.equal(h.pushes.length, 2, 'the held pass is handed over again: the backend may have lost it');
  h.ws = signedIn(BETA);
  await h.tp.refresh();
  assert.deepEqual(h.hosted.slice(1), ['DELETE /api/devtools/workspaces/7/team-pass/', 'POST /api/devtools/workspaces/8/team-pass/']);
  assert.deepEqual(h.pushes.at(-1).body.workspace, { id: 8, name: 'Other' });
  assert.deepEqual(h.pushes.at(-1).body.others, [], 'Acme is no longer pushed: its agents stop');
});

test('every workspace the person is in has its own pass; the active one is named apart', async () => {
  const h = harness();
  h.ws = signedIn(ACME, [BETA]);
  await h.tp.refresh();
  assert.deepEqual(h.hosted, ['POST /api/devtools/workspaces/7/team-pass/', 'POST /api/devtools/workspaces/8/team-pass/']);
  const { body } = h.pushes.at(-1);
  assert.deepEqual(body.workspace, ACME);
  assert.deepEqual(body.pass.workspace, ACME);
  assert.deepEqual(body.others.map((o) => [o.workspace, o.pass.workspace, o.reason]), [[BETA, BETA, '']]);
  assert.deepEqual(cloudgate.lastOthers(h.appDir), [BETA], 'remembered, for offline');
});

test('a switch keeps every pass: nothing is revoked or minted, only the active one changes', async () => {
  const h = harness();
  h.ws = signedIn(ACME, [BETA]);
  await h.tp.refresh();
  h.ws = signedIn(BETA, [ACME]);
  await h.tp.refresh();
  assert.equal(h.hosted.length, 2, 'the two first mints, no more');
  const { body } = h.pushes.at(-1);
  assert.deepEqual([body.workspace, body.others.map((o) => o.workspace)], [BETA, [ACME]]);
  assert.equal(h.switched, 2);
});

test('the team’s default edited in place (same id, another revision) mints again; an unchanged one does not', async () => {
  const h = harness();
  const made = (rev) => (ws) => res(201, { ...pass(ws), server: {}, harness: { id: 'ours', name: 'Ours' }, harness_rev: rev });
  h.ws = signedIn({ ...ACME, harness: 'ours', rev: 'r1' });
  h.mint = made('r1');
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.hosted.length, 1, 'same id, same revision: the pass held stands');
  h.ws = signedIn({ ...ACME, harness: 'ours', rev: 'r2' });
  h.mint = made('r2');
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2, 'a teammate edited it: minted again');
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
  // A server that names no revision (older than this) says nothing: never a mint on every refresh.
  h.ws = signedIn({ ...ACME, harness: 'ours' });
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
});

test('the team’s GitHub connected, refused or removed since the mint mints again, and the pass that lists it is pushed', async () => {
  const h = harness();
  const made = (github) => (ws) => res(201, { ...pass(ws), server: {}, github });
  h.ws = signedIn({ ...ACME, githubRev: '' });
  h.mint = made({});
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.hosted.length, 1, 'none then, none now: the pass held stands');
  const listed = { connection_id: 12, name: 'GitHub', usable: true, url: 'https://uat.varic.ai/llm/github/read', rev: 'g1' };
  h.ws = signedIn({ ...ACME, githubRev: 'g1' });
  h.mint = made(listed);
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2, 'a teammate connected GitHub: minted again');
  assert.deepEqual(h.pushes.at(-1).body.pass.github, listed);
  await h.tp.refresh();
  // A server that names no revision (older than this) says nothing: never a mint on every refresh.
  h.ws = signedIn(ACME);
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
});

test('a team database added, changed or removed since the mint mints again', async () => {
  const h = harness();
  const made = (databases) => (ws) => res(201, { ...pass(ws), server: {}, databases });
  h.ws = signedIn({ ...ACME, databasesRev: '' });
  h.mint = made({});
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.hosted.length, 1, 'none then, none now: the pass held stands');
  const listed = { items: [{ connection_id: 31, name: 'billing', engine: 'postgres', usable: true }], url: 'https://uat.varic.ai/llm/databases/read', rev: 'd1' };
  h.ws = signedIn({ ...ACME, databasesRev: 'd1' });
  h.mint = made(listed);
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2, 'a teammate added a database: minted again');
  assert.deepEqual(h.pushes.at(-1).body.pass.databases, listed);
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
});

test('a team key moved in another workspace re-mints that workspace\'s pass, read for it', async () => {
  const h = harness();
  h.ws = signedIn(ACME, [BETA]);
  await h.tp.refresh();
  h.keys = { signedIn: true, data: { keys: [] } };
  await h.tp.refresh();
  assert.deepEqual(h.keysRead, [7, 8]);
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 4);
});

test('no longer a member of the other workspace: its pass is dropped and the push says not_member', async () => {
  const h = harness();
  h.ws = signedIn(ACME, [BETA]);
  h.mint = (ws) => res(201, pass(ws, 1)); // near its end: the next refresh mints again
  await h.tp.refresh();
  h.mint = (ws) => (ws.id === 8 ? res(403, {}) : res(201, pass(ws, 1)));
  await h.tp.refresh();
  assert.deepEqual(h.pushes.at(-1).body.others, [{ workspace: BETA, pass: null, reason: 'not_member' }]);
});

test('offline: every workspace remembered is pushed, none with a pass', async () => {
  const h = harness();
  cloudgate.remember(h.appDir, true, ACME, [BETA]);
  h.ws = { signedIn: false, error: cloudgate.UNREACHABLE };
  await h.tp.refresh();
  assert.deepEqual(h.pushes.at(-1).body, { workspace: ACME, pass: null, reason: 'offline',
    others: [{ workspace: BETA, pass: null, reason: 'offline' }] });
});

test('the page is told each time the local backend holds another workspace, and only then', async () => {
  const h = harness();
  await h.tp.refresh();
  assert.equal(h.switched, 1, 'a fresh backend held none');
  h.keys = { signedIn: true, data: { keys: [] } };
  await h.tp.refresh(); // the same workspace's pass again
  assert.equal(h.switched, 1);
  h.ws = signedIn(BETA);
  await h.tp.refresh();
  assert.equal(h.switched, 2);
  h.pushAnswer = () => res(500, {});
  await h.tp.signedOut();
  assert.equal(h.switched, 2, 'not until the backend took it');
  h.pushAnswer = () => res(200, {});
  await h.fire();
  assert.equal(h.switched, 3);
});

test('a local backend that started again held none: it is told again once it holds one', async () => {
  const h = harness();
  await h.tp.refresh();
  await h.tp.serverStatus('exited');
  await h.tp.serverStatus('up');
  assert.equal(h.switched, 2);
});

// The real wiring: the page is TOLD (cloud-changed, which every list on it re-reads on), never
// reloaded — a reload is the whole window going blank and drawing again.
test('install: a workspace the local backend now holds is an event to the page, never a reload', async (t) => {
  const reloads = [];
  const sent = [];
  const partition = {
    fetch: async (url) => (url.endsWith('/csrf/') ? res(200, {}) : res(201, pass(ACME))),
    cookies: { get: async () => [{ name: 'csrftoken', value: 'C' }] },
  };
  const ctx = {
    apiUrl: 'https://uat.varic.ai', appDir: fs.mkdtempSync(path.join(os.tmpdir(), 'teampass-install-')),
    runtime: { baseUrl: LOCAL }, hostToken: 'HOST', session: { fromPartition: () => partition },
    win: { isDestroyed: () => false, webContents: { getURL: () => `${LOCAL}/devtools?tab=agents`, reload: () => reloads.push(1) } },
    send: (channel) => sent.push(channel), log: () => {},
  };
  let ws = signedIn(ACME);
  const cloud = { admitted: () => true, read: async (kind) => (kind === 'workspaces' ? ws : { signedIn: true, data: { keys: [{ provider: 'openai' }] } }) };
  t.mock.method(globalThis, 'fetch', async () => res(200, {}));
  const tp = teampass.install(ctx, cloud);
  t.after(() => tp.stop());
  await tp.refresh();
  await tp.refresh();
  assert.deepEqual([reloads.length, sent], [0, ['cloud-changed']], 'the first workspace held: told once, not reloaded');
  ws = signedIn(BETA, [ACME]);
  await tp.refresh();
  assert.deepEqual([reloads.length, sent], [0, ['cloud-changed', 'cloud-changed']], 'a real switch: told, not reloaded');
});

test('a team key added or removed since the mint: the pass is minted again, so local work can spend it', async () => {
  const h = harness();
  h.mint = (ws) => res(201, { ...pass(ws), vendors: [] });
  h.keys = { signedIn: true, data: { keys: [] } };
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 1, 'nothing changed: no mint');
  h.keys = { signedIn: true, data: { keys: [{ provider: 'openai', label: 'OpenAI' }] } };
  h.mint = (ws) => res(201, pass(ws));
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2, 'a new team key: minted again');
  assert.deepEqual(h.pushes.at(-1).body.pass.vendors, ['openai']);
  h.keys = { signedIn: true, data: { keys: [] } };
  h.mint = (ws) => res(201, { ...pass(ws), vendors: [] });
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 3, 'a removed team key: minted again');
  h.keys = { signedIn: true, error: 'unreachable' };
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 3, 'keys unreadable: the held pass stands');
});

test('a pass close to its end is minted again', async () => {
  const h = harness();
  h.mint = (ws) => res(201, pass(ws, 0.5));
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
});

test('a refused re-mint keeps the pass that still works; not_member drops it', async () => {
  const h = harness();
  h.mint = (ws) => res(201, pass(ws, 1));
  await h.tp.refresh();
  h.mint = () => res(429, { detail: 'slow down' });
  await h.tp.refresh();
  assert.equal(h.pushes.at(-1).body.pass.token, TOKEN, 'the held pass stands');
  h.mint = () => res(403, {});
  await h.tp.refresh();
  assert.deepEqual(h.pushes.at(-1).body, { workspace: ACME, pass: null, reason: 'not_member', others: [] });
});

test('sign-out revokes and pushes signed_out', async () => {
  const h = harness();
  await h.tp.refresh();
  await h.tp.signedOut();
  assert.deepEqual(h.hosted.at(-1), 'DELETE /api/devtools/workspaces/7/team-pass/');
  assert.deepEqual(h.pushes.at(-1).body, { workspace: null, pass: null, reason: 'signed_out', others: [] });
  h.admitted = false;
  await h.tp.refresh();
  assert.deepEqual(h.pushes.at(-1).body, { workspace: null, pass: null, reason: 'signed_out', others: [] });
});

test('a failed push retries with backoff until the local backend answers', async () => {
  const h = harness();
  let fails = 2;
  h.pushAnswer = () => (fails-- > 0 ? new Error('ECONNREFUSED') : res(200, {}));
  await h.tp.refresh();
  assert.equal(h.pushes.length, 0);
  const first = h.timers.find((t) => t.ms < 60e3);
  await h.fire();
  await h.fire();
  assert.equal(h.pushes.length, 1);
  assert.ok(first.ms >= 500);
});

test('the local backend started again: it forgot the pass, so it is pushed again', async () => {
  const h = harness();
  await h.tp.refresh();
  await h.tp.serverStatus('exited');
  await h.tp.serverStatus('up');
  assert.equal(h.pushes.length, 2);
  assert.equal(h.hosted.length, 1, 'pushed, not minted');
  await h.tp.serverStatus('up');
  assert.equal(h.pushes.length, 2, 'only on the way up');
});

test('Electron-free', () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/teampass'), 'utf8')));
});

test('holding() is the workspace the local backend took last, none until it took one', async () => {
  const h = harness();
  assert.equal(h.tp.holding(), null);
  h.pushAnswer = () => res(500, {});
  await h.tp.refresh();
  assert.equal(h.tp.holding(), null, 'not until the backend took it');
  h.pushAnswer = () => res(200, {});
  await h.fire();
  assert.equal(h.tp.holding(), 7);
  await h.tp.signedOut();
  assert.equal(h.tp.holding(), null);
});

test('the team server connected, removed or tested since the mint: the pass is minted again', async () => {
  // The server's own fingerprint of the listing, on the pass and on the read alike.
  const listed = { models: ['qwen'], checks: { models: { qwen: { verdict: 'ready' } } }, fingerprint: 'f-tested' };
  const h = harness({ });
  h.mint = (ws) => res(201, { ...pass(ws), vendors: ['openai', 'endpoint'], server: { models: ['qwen'], checks: {}, fingerprint: 'f-untested' } });
  h.server = { signedIn: true, data: { connected: true, models: ['qwen'], checks: { models: {} }, listing: 'f-untested' } };
  await h.tp.refresh();
  await h.tp.refresh();
  const mints = () => h.hosted.filter((c) => c.startsWith('POST')).length;
  assert.equal(mints(), 1, 'nothing moved: the held pass stands');
  h.server = { signedIn: true, data: { connected: true, ...listed, listing: 'f-tested' } };
  await h.tp.refresh();
  assert.equal(mints(), 2, 'a model passed Test since: minted again, so it can be picked here');
  h.mint = (ws) => res(201, { ...pass(ws), vendors: ['openai', 'endpoint'], server: listed });
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(mints(), 3);
  h.server = { signedIn: true, data: { connected: false } };
  await h.tp.refresh();
  assert.equal(mints(), 4, 'the server disconnected: minted again, so nothing spends it');
  h.server = { signedIn: true, data: { connected: true }, error: 'unreachable' };
  h.mint = (ws) => res(201, pass(ws));
  await h.tp.refresh();
  assert.equal(mints(), 4, 'unreadable: the held pass stands');
});

test('an older hosted server (its pass names no listing) is not read as "moved" on every refresh', async () => {
  const h = harness();
  h.mint = (ws) => res(201, { ...pass(ws), vendors: ['openai', 'endpoint'] }); // no `server`
  h.server = { signedIn: true, data: { connected: true, models: ['qwen'], checks: {} } };
  for (let i = 0; i < 4; i += 1) await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 1, 'one mint, no loop toward 429');
  h.keys = { signedIn: true, data: { keys: [] } };
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2, 'a key change still mints again');
});

test('the team’s default harness changed since the mint (here or on the hosted page): the pass is minted again', async () => {
  const h = harness();
  h.ws = signedIn({ ...ACME, harness: null });
  h.mint = (ws) => res(201, { ...pass(ws), harness: {} });
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 1, 'nothing changed: no mint');
  h.ws = signedIn({ ...ACME, harness: 'claude' });
  h.mint = (ws) => res(201, { ...pass(ws), harness: { id: 'claude' } });
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2, 'a new default: minted again');
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 2);
});

test('a team sign-in is never a team key: a subscription row does not move the pass', async () => {
  const h = harness();
  await h.tp.refresh();
  h.keys = { signedIn: true, data: { keys: [{ provider: 'openai' }, { provider: 'subscription' }] } };
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 1);
});

test('rows the server last gave, read while it cannot be reached, never move the pass', async () => {
  const h = harness();
  await h.tp.refresh();
  // Offline: the read answers the noted rows WITH its error. Different rows, but not news.
  h.keys = { signedIn: true, data: { keys: [] }, error: 'Your Varic server could not be reached.', at: '2026-10-23T10:00:00Z' };
  await h.tp.refresh();
  assert.equal(h.hosted.filter((c) => c.startsWith('POST')).length, 1);
});

test('every workspace is checked at once, its two reads together: a team write waits on this', async () => {
  let open = 0;
  let most = 0;
  const h = harness({
    read: async (kind, _id, ws) => {
      if (kind === 'workspaces') return h.ws;
      open += 1;
      most = Math.max(most, open);
      await new Promise((r) => setTimeout(r, 5));
      open -= 1;
      return kind === 'endpoint' ? h.server : h.keys;
    },
  });
  h.ws = signedIn(ACME, [BETA, { id: 9, name: 'Third' }]);
  await h.tp.refresh();
  await h.tp.refresh(); // passes held: each workspace's keys and server are read
  assert.equal(most, 6, 'three workspaces, two reads each, all in flight together');
});

test('another workspace’s default harness changed: its pass is minted again too', async () => {
  const h = harness();
  h.ws = signedIn({ ...ACME, harness: null }, [{ ...BETA, harness: null }]);
  h.mint = (ws) => res(201, { ...pass(ws), harness: {} });
  await h.tp.refresh();
  const before = h.hosted.filter((c) => c.startsWith('POST')).length;
  h.ws = signedIn({ ...ACME, harness: null }, [{ ...BETA, harness: 'claude' }]);
  await h.tp.refresh();
  assert.deepEqual(h.hosted.filter((c) => c.startsWith('POST')).slice(before), ['POST /api/devtools/workspaces/8/team-pass/']);
});
