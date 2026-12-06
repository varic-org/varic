// The team's AI keys and model server, changed from the app's own page (lib/cloudkeys.js, sent
// by lib/cloudwrite.js) and read back through lib/cloudread.js — with the last answer kept for
// offline. A key passes through to the hosted server and nowhere else.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');

const cloudkeys = require('../lib/cloudkeys');
const cloudwrite = require('../lib/cloudwrite');
const cloudgate = require('../lib/cloudgate');
const teamnote = require('../lib/teamnote');
const { HOSTED, json, rig } = require('./cloudview_kit');

const RUN = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const WORKSPACES = [
  { id: 4, name: 'Other', status: 'active', is_active: false },
  { id: 7, name: 'Acme', status: 'active', is_active: true },
];
const refused = { refused: cloudkeys.NOT_A_CHANGE };
const built = (args) => cloudkeys.ask(args).build?.(cloudkeys.ask(args).workspace);

async function app() {
  const r = await rig();
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  const calls = () => r.fetched.map(([url, opts]) => `${opts.method || 'GET'} ${url.slice(HOSTED.length)}`);
  return { ...r, calls, write: (args) => r.channels['cloud-project-write'](r.page, args), read: (ask) => r.channels['cloud-read'](r.page, ask) };
}

function serve(jar, table) {
  jar.answer = async (url, opts = {}) => {
    const at = new URL(url);
    const body = table[`${opts.method || 'GET'} ${at.pathname}${at.search}`];
    if (body === undefined) return json(404, { detail: 'no' });
    return typeof body === 'number' ? json(body, { detail: 'refused here' }) : json(200, body);
  };
}

test('each team change is one fixed request on the active workspace', () => {
  assert.deepEqual(built({ workspace_id: 7, action: 'team-key-save', provider: 'openai', key: ' sk-1234 ' }),
    { method: 'PUT', pathname: '/api/devtools/workspaces/7/ai-keys/', body: { provider: 'openai', key: 'sk-1234' } });
  assert.deepEqual(built({ workspace_id: 7, action: 'team-key-remove', provider: 'gemini' }),
    { method: 'DELETE', pathname: '/api/devtools/workspaces/7/ai-keys/gemini/' });
  const test = built({ workspace_id: 7, action: 'team-server-test', base_url: 'https://llm.acme.com', token: 't', model: '' });
  assert.deepEqual([test.method, test.pathname, test.body], ['POST', '/api/devtools/workspaces/7/endpoint/checks/',
    { base_url: 'https://llm.acme.com', token: 't', model: '', stored: false }]);
  const save = built({ workspace_id: 7, action: 'team-server-save', base_url: 'https://llm.acme.com', token: '', model: 'm', check_run_id: RUN });
  assert.deepEqual([save.method, save.pathname, save.body.check_run_id], ['PUT', '/api/devtools/workspaces/7/endpoint/', RUN]);
  assert.equal(built({ workspace_id: 7, action: 'team-server-remove' }).pathname, '/api/devtools/workspaces/7/endpoint/');
  assert.equal(built({ workspace_id: 7, action: 'team-server-stop', run_id: RUN }).pathname, `/api/devtools/endpoint/checks/${RUN}/cancel/`);
});

test('a sign-in is never a team key, and nothing but the listed fields is sent', () => {
  for (const args of [
    { workspace_id: 7, action: 'team-key-save', provider: 'subscription', key: 'sk-ant-oat01-xxxxxxxx' },
    { workspace_id: 7, action: 'team-key-remove', provider: 'subscription' },
    { workspace_id: 7, action: 'team-key-save', provider: 'openai', key: '' },
    { workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk\nX' },
    { workspace_id: 7, action: 'team-key-save', provider: '../logout', key: 'sk-1' },
    { workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk-1', project_id: 4 },
    { action: 'team-key-save', provider: 'openai', key: 'sk-1' },
    { workspace_id: '7', action: 'team-key-remove', provider: 'openai' },
    { workspace_id: 7, action: 'team-server-save', base_url: 'https://x', check_run_id: '../x' },
    { workspace_id: 7, action: 'team-server-test', base_url: 'https://x', stored: 'yes' },
    { workspace_id: 7, action: 'team-server-remove', path: '/api/devtools/logout/' },
    { workspace_id: 7, action: 'team-server-stop', run_id: 'nope' },
    { workspace_id: 7, action: 'team-anything' },
  ]) assert.deepEqual(cloudkeys.ask(args), refused, JSON.stringify(args));
});

test('a team key is sent with the hosted sign-in, and the key never comes back', async () => {
  const { write, calls, fetched, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'PUT /api/devtools/workspaces/7/ai-keys/': { keys: [{ provider: 'openai', label: 'OpenAI' }], key: 'sk-SECRET' } });
  const res = await write({ workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk-SECRET' });
  assert.deepEqual(res, { ok: true });
  assert.deepEqual(calls(), ['GET /api/devtools/workspaces/', 'GET /api/devtools/csrf/', 'PUT /api/devtools/workspaces/7/ai-keys/']);
  assert.equal(fetched.at(-1)[1].headers['X-CSRFToken'], 'CSRF');
  assert.ok(!JSON.stringify(res).includes('SECRET'));
});

test('every team key or server change mints the team pass again and tells the page; a Test does not', async () => {
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  minted.length = 0; // signing in minted one
  const write = (args) => r.channels['cloud-project-write'](r.page, args);
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'PUT /api/devtools/workspaces/7/ai-keys/': {}, 'DELETE /api/devtools/workspaces/7/ai-keys/openai/': {},
    'DELETE /api/devtools/workspaces/7/endpoint/': { connected: false }, 'POST /api/devtools/workspaces/7/endpoint/checks/': { run_id: RUN } });
  await write({ workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk-1' });
  await write({ workspace_id: 7, action: 'team-key-remove', provider: 'openai' });
  await write({ workspace_id: 7, action: 'team-server-remove' });
  assert.equal(minted.length, 3);
  assert.deepEqual(r.sent.map(([c]) => c), ['cloud-changed', 'cloud-changed', 'cloud-changed'], 'pickers read again after the new pass');
  await write({ workspace_id: 7, action: 'team-server-test', base_url: '', token: '', model: 'm', stored: true });
  assert.equal(minted.length, 3, 'a Test changes nothing yet: its result is read back');
});

test('Check asks the vendor about the team\'s stored key: the verdict comes back, no key, no new pass', async () => {
  assert.deepEqual(built({ workspace_id: 7, action: 'team-key-check', provider: 'openai' }).pathname, '/api/devtools/workspaces/7/ai-keys/openai/check/');
  for (const args of [
    { workspace_id: 7, action: 'team-key-check', provider: 'subscription' },
    { workspace_id: 7, action: 'team-key-check', provider: '../logout' },
    { workspace_id: 7, action: 'team-key-check', provider: 'openai', key: 'sk-1' },
    { action: 'team-key-check', provider: 'openai' },
  ]) assert.deepEqual(cloudkeys.ask(args), refused, JSON.stringify(args));
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  minted.length = 0;
  const write = (args) => r.channels['cloud-project-write'](r.page, args);
  const table = { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'POST /api/devtools/workspaces/7/ai-keys/openai/check/': { ok: false, at: '2026-12-06T10:00:00Z', error: 'Refused', key: 'sk-SECRET' } };
  serve(r.jar, table);
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-key-check', provider: 'openai' }),
    { ok: true, data: { ok: false, at: '2026-12-06T10:00:00Z', error: 'Refused' } });
  assert.equal(minted.length, 0, 'nothing the pass carries moved');
  assert.deepEqual(r.sent, []);
  // The vendor could not be asked (`ok: null`) is an answer; anything else is not a verdict.
  table['POST /api/devtools/workspaces/7/ai-keys/openai/check/'] = { ok: null, at: '', error: '' };
  assert.equal((await write({ workspace_id: 7, action: 'team-key-check', provider: 'openai' })).data.ok, null);
  table['POST /api/devtools/workspaces/7/ai-keys/openai/check/'] = { ok: 'yes' };
  assert.equal((await write({ workspace_id: 7, action: 'team-key-check', provider: 'openai' })).ok, false);
  assert.equal((await write({ workspace_id: 4, action: 'team-key-check', provider: 'openai' })).error, cloudkeys.SWITCHED);
});

test('a read finding the team’s rows changed since (a teammate) mints the pass again; the same rows do not', async () => {
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  const read = (ask) => r.channels['cloud-read'](r.page, ask);
  minted.length = 0; // signing in minted one
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/endpoint/': { connected: false } });
  await read({ kind: 'endpoint' });
  await read({ kind: 'endpoint' });
  assert.equal(minted.length, 0);
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/endpoint/': { connected: true, models: ['m'] } });
  await read({ kind: 'endpoint' });
  await new Promise((done) => setImmediate(done));
  assert.equal(minted.length, 1);
});

test('Test server and its save answer only the run id and the non-secret status', async () => {
  const { write, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'POST /api/devtools/workspaces/7/endpoint/checks/': { run_id: RUN, extra: 'x' },
    'PUT /api/devtools/workspaces/7/endpoint/': { connected: true, host: 'https://llm.acme.com', models: ['m'], auth_token: 'SECRET' } });
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-server-test', base_url: 'https://llm.acme.com', token: 'SECRET', model: '' }), { ok: true, data: { run_id: RUN } });
  const saved = await write({ workspace_id: 7, action: 'team-server-save', base_url: 'https://llm.acme.com', token: 'SECRET', model: '', check_run_id: RUN });
  assert.deepEqual(saved, { ok: true, data: { connected: true, host: 'https://llm.acme.com', models: ['m'] } });
});

test('the server\'s refusal is the sentence the page is given', async () => {
  const { write, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {}, 'PUT /api/devtools/workspaces/7/endpoint/': 409 });
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-server-save', base_url: 'https://x', token: '', model: '' }), { ok: false, error: 'refused here' });
});

test('the team server and a run are read by kind; a run names its id and a whole after', async () => {
  const { read, calls, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/endpoint/': { connected: false },
    [`GET /api/devtools/endpoint/checks/${RUN}/?after=3`]: { run_id: RUN, state: 'running' } });
  assert.deepEqual(await read({ kind: 'endpoint' }), { signedIn: true, data: { connected: false }, workspace: { id: 7, name: 'Acme' } });
  assert.deepEqual(await read({ kind: 'endpointRun', id: RUN, after: 3 }), { signedIn: true, data: { run_id: RUN, state: 'running' } });
  assert.equal(calls().at(-1), `GET /api/devtools/endpoint/checks/${RUN}/?after=3`, 'a run is nobody\'s workspace: no list read first');
  for (const after of [undefined, -1, 1.5, '3', '3&x=1']) {
    assert.match((await read({ kind: 'endpointRun', id: RUN, after })).error, /not something the app reads/, String(after));
  }
  assert.match((await read({ kind: 'endpoint', after: 2 })).error, /not something the app reads/);
});

test('offline, the team rows are the last ones the server gave, marked with when; signing out forgets them', async () => {
  const { read, jar, ctx } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [{ provider: 'openai' }] } });
  cloudgate.remember(ctx.appDir, true, { id: 7, name: 'Acme' });
  assert.deepEqual(await read({ kind: 'aiKeys' }), { signedIn: true, data: { keys: [{ provider: 'openai' }] }, workspace: { id: 7, name: 'Acme' } });
  jar.answer = async () => { throw new Error('net::ERR_INTERNET_DISCONNECTED'); };
  const off = await read({ kind: 'aiKeys' });
  assert.deepEqual(off.data, { keys: [{ provider: 'openai' }] });
  assert.equal(off.error, cloudgate.UNREACHABLE);
  assert.ok(Date.parse(off.at) > 0);
  assert.deepEqual(await read({ kind: 'endpoint' }), { signedIn: false, error: cloudgate.UNREACHABLE }, 'nothing noted: nothing to show');
  // The front door up and the app behind it answering 502: the same last-seen rows.
  jar.answer = async (url) => (new URL(url).pathname === '/api/devtools/workspaces/' ? json(200, WORKSPACES) : json(502, {}));
  const down = await read({ kind: 'aiKeys' });
  assert.deepEqual([down.data, down.error], [{ keys: [{ provider: 'openai' }] }, cloudgate.UNREACHABLE]);
  assert.ok(!fs.readFileSync(path.join(ctx.appDir, teamnote.TEAM_FILE), 'utf8').includes('csrftoken'));
  cloudgate.remember(ctx.appDir, false);
  assert.equal(fs.existsSync(path.join(ctx.appDir, teamnote.TEAM_FILE)), false);
});

test('Electron-free', () => {
  assert.ok(!/require\('electron'\)/.test(fs.readFileSync(require.resolve('../lib/cloudkeys'), 'utf8')));
});

test('a change for a workspace the person switched away from is refused, and nothing is sent', async () => {
  const { write, calls, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {}, 'PUT /api/devtools/workspaces/4/ai-keys/': {} });
  const res = await write({ workspace_id: 4, action: 'team-key-save', provider: 'openai', key: 'sk-1' });
  assert.deepEqual(res, { ok: false, error: cloudkeys.SWITCHED });
  assert.deepEqual(calls(), ['GET /api/devtools/workspaces/'], 'only the active workspace was asked; nothing written');
});

test('a save that landed answers ok even when minting the new pass fails, and the next change still mints', async () => {
  let fail = false;
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); if (fail) throw new Error('mint refused'); } } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  minted.length = 0;
  fail = true; // from here: the hosted server refuses to mint
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {}, 'PUT /api/devtools/workspaces/7/ai-keys/': {} });
  const write = (args) => r.channels['cloud-project-write'](r.page, args);
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk-1' }), { ok: true });
  fail = false;
  await write({ workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk-2' });
  assert.equal(minted.length, 2, 'a rejected re-mint does not swallow the next one');
});

test('offline notes keep no server address, and are not rewritten when nothing changed', async () => {
  const { read, jar, ctx } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/endpoint/': { connected: true, host: 'https://llm.acme.com', models: ['m'] } });
  const live = await read({ kind: 'endpoint' });
  assert.equal(live.data.host, 'https://llm.acme.com', 'the page is told the address; the disk is not');
  const file = path.join(ctx.appDir, teamnote.TEAM_FILE);
  assert.ok(!fs.readFileSync(file, 'utf8').includes('llm.acme.com'));
  const when = fs.statSync(file).mtimeMs;
  fs.utimesSync(file, new Date(0), new Date(0));
  await read({ kind: 'endpoint' });
  assert.equal(fs.statSync(file).mtimeMs, 0, 'the same rows: no write');
  assert.ok(when > 0);
});

test('"last seen" stays true: the same rows are noted again once a minute has passed', async () => {
  const { read, jar, ctx } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [] } });
  await read({ kind: 'aiKeys' });
  const file = path.join(ctx.appDir, teamnote.TEAM_FILE);
  const old = new Date(Date.now() - 5 * 60e3).toISOString();
  const note = JSON.parse(fs.readFileSync(file, 'utf8'));
  note['7:aiKeys'].at = old;
  fs.writeFileSync(file, JSON.stringify(note));
  await read({ kind: 'aiKeys' });
  assert.ok(Date.parse(teamnote.lastTeam(ctx.appDir, 7, 'aiKeys').at) > Date.parse(old) + 60e3, 'noted again: the last successful read');
});

test('a slow server is offline after a short wait once there is a last-seen answer, never before', async () => {
  const { read, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [] },
    'GET /api/devtools/projects/': [] });
  const real = AbortSignal.timeout;
  const waits = [];
  AbortSignal.timeout = (ms) => { waits.push(ms); return real.call(AbortSignal, ms); };
  try {
    await read({ kind: 'aiKeys' });
    assert.ok(waits.splice(0).every((ms) => ms === 8000), 'nothing noted to fall back on yet: the full wait');
    await read({ kind: 'aiKeys' });
    const team = waits.splice(0);
    await read({ kind: 'projects' });
    assert.ok(team.length && team.every((ms) => ms <= 2500), `with a last-seen answer, team reads give up soon: ${team}`);
    assert.ok(waits.every((ms) => ms === 8000), 'other reads keep the full wait');
  } finally {
    AbortSignal.timeout = real;
  }
});

test('the team’s default harness: set or cleared on the drawn workspace, the pass minted again; nothing else rides', async () => {
  const req = (args) => { const { method, pathname, body } = built(args); return { method, pathname, body }; };
  assert.deepEqual(req({ workspace_id: 7, action: 'team-harness-save', harness_id: 'claude' }),
    { method: 'PATCH', pathname: '/api/devtools/workspaces/7/', body: { harness_id: 'claude' } });
  assert.deepEqual(req({ workspace_id: 7, action: 'team-harness-clear' }),
    { method: 'PATCH', pathname: '/api/devtools/workspaces/7/', body: { harness_id: '' } });
  for (const bad of [
    { workspace_id: 7, action: 'team-harness-save', harness_id: '' },
    { workspace_id: 7, action: 'team-harness-save', harness_id: '../x' },
    { workspace_id: 7, action: 'team-harness-save', harness_id: 'claude', name: 'Renamed' },
    { workspace_id: 7, action: 'team-harness-clear', harness_id: 'claude' },
  ]) assert.equal(cloudkeys.ask(bad).refused, cloudkeys.NOT_A_CHANGE, JSON.stringify(bad));

  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  minted.length = 0;
  const write = (args) => r.channels['cloud-project-write'](r.page, args);
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'PATCH /api/devtools/workspaces/7/': { id: 7, harness_id: 'claude', harness_name: 'Claude', role: 'member' } });
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-harness-save', harness_id: 'claude' }),
    { ok: true, data: { harness_id: 'claude', harness_name: 'Claude' } });
  assert.equal(minted.length, 1, 'the pass carries the team’s harness here');
  assert.equal((await write({ workspace_id: 8, action: 'team-harness-clear' })).error, cloudkeys.SWITCHED);
});

test('a team change that chose the team’s harness says so to the page, its name cleaned', async () => {
  const r = await rig({ hooks: { onChange: async () => {} } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {}, 'PUT /api/devtools/workspaces/7/ai-keys/': {} });
  const plain = r.jar.answer;
  r.jar.answer = async (url, opts) => {
    const res = await plain(url, opts);
    if (opts?.method === 'PUT') res.headers = { get: (h) => (h === 'x-varic-harness-set' ? 'Qwen3.6-35B%07' : null) };
    return res;
  };
  const out = await r.channels['cloud-project-write'](r.page, { workspace_id: 7, action: 'team-key-save', provider: 'openai', key: 'sk-1' });
  assert.deepEqual(out, { ok: true, harness_set: 'Qwen3.6-35B' });
});

test('the team pass’s own reads only note: they never start another mint', async () => {
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  minted.length = 0;
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [] } });
  await r.channels['cloud-read'](r.page, { kind: 'aiKeys' }); // the page's: noted
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [{ provider: 'openai' }] } });
  const got = await r.cloud.read('aiKeys', undefined, { id: 7, name: 'Acme' }); // the pass's, rows changed
  await new Promise((done) => setImmediate(done));
  assert.deepEqual(got.data, { keys: [{ provider: 'openai' }] });
  assert.equal(minted.length, 0);
  assert.equal(r.fetched.filter(([u]) => u.endsWith('/api/devtools/workspaces/')).length, 1,
    'a workspace main just read is not asked for again');
});

test('a note the disk refuses never turns page reads into a re-mint loop', async () => {
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  const read = (ask) => r.channels['cloud-read'](r.page, ask);
  minted.length = 0;
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [] } });
  await read({ kind: 'aiKeys' });
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/ai-keys/': { keys: [{ provider: 'openai' }] } });
  const real = teamnote.rememberTeam;
  teamnote.rememberTeam = () => { throw new Error('EACCES'); };
  try {
    await read({ kind: 'aiKeys' });
    await read({ kind: 'aiKeys' });
  } finally {
    teamnote.rememberTeam = real;
  }
  await new Promise((done) => setImmediate(done));
  assert.equal(minted.length, 0, 'not noted, not news');
});

test('a Test server run’s rows are one request each, never a workspace lookup first', async () => {
  const r = await rig({});
  serve(r.jar, { [`GET /api/devtools/endpoint/checks/${RUN}/?after=3`]: { run_id: RUN, rows: [] } });
  r.fetched.length = 0;
  await r.channels['cloud-read'](r.page, { kind: 'endpointRun', id: RUN, after: 3 });
  assert.equal(r.fetched.length, 1);
});

const HID = 'ab'.repeat(16);
const GW = 'openrouter/meta-llama/llama-4-maverick';
const ROLES = { name: ' Ours ', description: 'For everyone.\nOn the gateway.', worker_model: GW, review_model: GW, worker_effort: '', review_effort: 'high',
  premap_enabled: true, arch_review_enabled: false, agent_models: { bughunter: GW } };

test('a team harness: made, changed and deleted in the drawn workspace, each one fixed request', () => {
  const sent = { ...ROLES, name: 'Ours' };
  assert.deepEqual(built({ workspace_id: 7, action: 'team-harness-create', ...ROLES }).body, { ...sent, workspace_id: 7 });
  const made = built({ workspace_id: 7, action: 'team-harness-create', ...ROLES });
  assert.deepEqual([made.method, made.pathname], ['POST', '/api/devtools/harnesses/']);
  const changed = built({ workspace_id: 7, action: 'team-harness-update', harness_id: HID, ...ROLES });
  assert.deepEqual([changed.method, changed.pathname, changed.body], ['PUT', `/api/devtools/harnesses/${HID}/?workspace_id=7`, sent]);
  const gone = built({ workspace_id: 7, action: 'team-harness-delete', harness_id: HID });
  assert.deepEqual([gone.method, gone.pathname, gone.body], ['DELETE', `/api/devtools/harnesses/${HID}/?workspace_id=7`, undefined]);
});

test('a team harness is checked field by field: nothing of another shape, and nothing else, rides', () => {
  const create = (over) => ({ workspace_id: 7, action: 'team-harness-create', ...ROLES, ...over });
  for (const bad of [
    create({ name: '   ' }), create({ name: 'x'.repeat(101) }), create({ name: 'a\u0007b' }), create({ description: 'd'.repeat(501) }),
    create({ description: 'a\u0000b' }), create({ worker_model: 'm'.repeat(101) }), create({ worker_model: 'two words' }),
    create({ review_model: 'a\nb' }), create({ review_model: '' }), create({ worker_effort: 'HIGH!' }), create({ review_effort: null }),
    create({ premap_enabled: 'yes' }), create({ arch_review_enabled: 1 }), create({ agent_models: { codezilla: GW } }),
    create({ agent_models: { bughunter: 'two words' } }), create({ agent_models: [GW] }), create({ is_builtin: true }),
    create({ workspace_id: 0 }), create({ id: HID }), (({ description, ...rest }) => rest)(create({})),
    { workspace_id: 7, action: 'team-harness-update', harness_id: 'claude', ...ROLES },
    { workspace_id: 7, action: 'team-harness-update', harness_id: `${HID}/../x`, ...ROLES },
    { workspace_id: 7, action: 'team-harness-update', ...ROLES },
    { workspace_id: 7, action: 'team-harness-delete', harness_id: 'claude' },
    { workspace_id: 7, action: 'team-harness-delete', harness_id: HID, name: 'x' },
  ]) assert.equal(cloudkeys.ask(bad).refused, cloudkeys.NOT_A_CHANGE, JSON.stringify(bad));
});

test('a team harness write lands on the active workspace alone, mints the pass again, and answers its row and nothing more', async () => {
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  minted.length = 0;
  const write = (args) => r.channels['cloud-project-write'](r.page, args);
  const row = { id: HID, team: true, is_builtin: false, ...ROLES, name: 'Ours', provider: '', listed: true, owner_email: 'x@acme.com' };
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {}, 'POST /api/devtools/harnesses/': row,
    [`PUT /api/devtools/harnesses/${HID}/?workspace_id=7`]: row, [`DELETE /api/devtools/harnesses/${HID}/?workspace_id=7`]: { ok: true } });
  const made = await write({ workspace_id: 7, action: 'team-harness-create', ...ROLES });
  const { provider, listed, owner_email, ...picked } = row;
  assert.deepEqual(made, { ok: true, data: picked });
  assert.equal((await write({ workspace_id: 7, action: 'team-harness-update', harness_id: HID, ...ROLES })).ok, true);
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-harness-delete', harness_id: HID }), { ok: true, data: { ok: true } });
  assert.equal(minted.length, 3, 'each one mints the pass again: the default may be the one changed');
  assert.equal((await write({ workspace_id: 8, action: 'team-harness-create', ...ROLES })).error, cloudkeys.SWITCHED);
  // The team's default is not deleted from under it: the server's own sentence, never an "agents" ask.
  r.jar.answer = async (url, opts = {}) => (opts.method === 'DELETE' ? json(409, { detail: 'It is the team’s default — choose another first.' })
    : json(200, url.endsWith('/workspaces/') ? WORKSPACES : {}));
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-harness-delete', harness_id: HID }),
    { ok: false, error: 'It is the team’s default — choose another first.' });
  // A row that is not a team's is never handed back as one.
  r.jar.answer = async (url) => json(200, url.endsWith('/workspaces/') ? WORKSPACES : { ...row, team: false });
  assert.equal((await write({ workspace_id: 7, action: 'team-harness-create', ...ROLES })).ok, false);
});

test('the team’s harnesses are read for the active workspace: its team rows alone, picked field by field', async () => {
  const r = await app();
  const row = { id: HID, team: true, is_builtin: false, ...ROLES, name: 'Ours', listed: true };
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/harnesses/?workspace_id=7': {
    harnesses: [{ id: 'claude', is_builtin: true, team: false, name: 'Claude' }, { ...row, id: 'cd'.repeat(16), team: false }, row],
    models: [{ id: 'm' }], key_sources: { openai: 'workspace' } } });
  const { listed, ...picked } = row;
  assert.deepEqual(await r.read({ kind: 'teamHarnesses' }), { signedIn: true, data: { harnesses: [picked] }, workspace: { id: 7, name: 'Acme' } });
  serve(r.jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/harnesses/?workspace_id=7': { models: [] } });
  assert.match((await r.read({ kind: 'teamHarnesses' })).error, /did not list its harnesses/);
});
