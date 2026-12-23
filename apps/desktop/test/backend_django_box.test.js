// The backend: the box agents the app starts beside the server (one per personal workspace:
// its agents and setup), and what add-project hands the server about how a project
// pays for Claude. The server is test/backend_django_kit.js's HTTP stand-in; where a child's
// life matters, the REAL Supervisor runs over children that are only event emitters.
const { test } = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('events');
const fs = require('fs');
const os = require('os');
const path = require('path');

const django = require('../lib/backend/django');
const children = require('../lib/backend/children');
const { Supervisor } = require('../lib/supervisor');
const { HOST_TOKEN, UI, signInOk, shown, started } = require('./backend_django_kit');

const BOX_ALLOWED = [
  'HOME', 'LANG', 'PATH', 'PYTHONPATH', 'PYTHONPYCACHEPREFIX', 'PYTHONUNBUFFERED', 'TMPDIR',
  'VARIC_HOST_TOKEN', 'VARIC_HOST_WORK_KINDS', 'VARIC_MISE_BIN', 'VARIC_RUNTIME_STORE', 'VARIC_URL',
  'VARIC_WORKSPACE_ROOT',
];
const SERVICES = path.resolve(__dirname, '..', '..', '..', 'services');
const BOX = 'POST /api/devtools/host/local-box/';
const PROJECTS = 'GET /api/devtools/host/local-projects/';
const ticks = () => new Promise((r) => setTimeout(r, 20));
const until = async (met) => { while (!met()) await new Promise((r) => setImmediate(r)); };

// The app's own environment at its worst: every secret a shell could export, and the app's
// host token under the very name the box agent reads its own from.
const PLANTED = {
  ANTHROPIC_API_KEY: 'sk-ant-PLANTED', ANTHROPIC_AUTH_TOKEN: 'PLANTED', ANTHROPIC_BASE_URL: 'http://PLANTED',
  CLAUDE_CODE_OAUTH_TOKEN: 'PLANTED', OPENAI_API_KEY: 'PLANTED', VARIC_HOST_TOKEN: HOST_TOKEN,
  VARIC_INSTALL_SECRET: 'PLANTED', SOME_HOST_TOKEN: 'PLANTED', VARIC_ALLOW_AMBIENT_AUTH: '1',
  VARIC_HOST_WORK_KINDS: 'tickets,PLANTED', VARIC_WORKSPACE_ROOT: '/PLANTED', VARIC_URL: 'http://PLANTED',
};
async function withEnv(planted, fn) {
  const before = { ...process.env };
  Object.assign(process.env, planted);
  try { return await fn(); } finally {
    for (const k of Object.keys(planted)) { if (k in before) process.env[k] = before[k]; else delete process.env[k]; }
  }
}

// The server's side of the ask: a new token for every box the app does not name as live.
function minting(boxes = [9]) {
  const minted = [];
  const route = (req, { live }) => {
    if (req.headers['x-varic-host-token'] !== HOST_TOKEN) return [403, { detail: 'Forbidden' }];
    return [200, boxes.filter((id) => !live.includes(id)).map((id) => {
      minted.push(`vbh_BOX${minted.length + 1}`);
      return { box_id: id, token: minted[minted.length - 1] };
    })];
  };
  return { minted, route };
}

function realSupervisor() {
  const procs = [];
  const spawnFn = (command, args, opts) => {
    const proc = new EventEmitter();
    Object.assign(proc, { args, env: opts.env });
    proc.kill = (sig) => { proc.killedWith = proc.killedWith || sig; setImmediate(() => proc.emit('exit', null, sig)); return true; };
    procs.push(proc);
    return proc;
  };
  const supervisor = new Supervisor({ serverSpec: { command: 'python', args: ['server'], env: {}, cwd: '/' }, spawnFn });
  supervisor.start();
  return { supervisor, procs, agents: () => procs.filter((p) => p.args.includes('host_agent.main')) };
}

test('afterStart starts the box agent with exactly the contract\'s argv and an env built from nothing', async () => {
  const { minted, route } = minting();
  const { ctx, server } = await started({ 'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: route });
  try {
    // The three names it may inherit are set here, so the list below is the same on a CI box
    // with no TMPDIR as on a laptop.
    const inherited = { HOME: '/home/someone', LANG: 'en_US.UTF-8', TMPDIR: '/var/tmp/someone' };
    await withEnv({ ...PLANTED, ...inherited }, async () => assert.deepEqual(await django.afterStart(ctx), { ok: true }));
    assert.deepEqual(ctx.supervisor.added.map((a) => a.id), ['box:9']);
    const spec = ctx.supervisor.added[0].spec;
    assert.equal(spec.command, '/venv/bin/python');
    assert.deepEqual(spec.args, ['-m', 'proc_core.tether', 'host_agent.main', 'run', '--local']);
    assert.equal(spec.cwd, SERVICES);
    assert.deepEqual(Object.keys(spec.env).sort(), BOX_ALLOWED);
    assert.equal(spec.env.VARIC_URL, server.baseUrl);
    assert.equal(spec.env.VARIC_HOST_WORK_KINDS, 'setup,agents,rulebook_scan');
    assert.equal(spec.env.VARIC_WORKSPACE_ROOT, path.join(ctx.dataDir, 'box', '9'));
    assert.equal(spec.env.PYTHONPATH, SERVICES);
    // R743: one runtime store for every profile, never under APP_DIR; mise beside claude-cli,
    // and not on PATH.
    assert.equal(spec.env.VARIC_RUNTIME_STORE, children.runtimeStore({ HOME: '/home/someone' }));
    assert.ok(!spec.env.VARIC_RUNTIME_STORE.startsWith(ctx.dataDir));
    assert.match(spec.env.VARIC_MISE_BIN, /[/\\]mise[/\\]mise(\.exe)?$/);
    assert.ok(!spec.env.PATH.split(path.delimiter).includes(path.dirname(spec.env.VARIC_MISE_BIN)));
    // The BOX token, under the name the server's env uses for the app's: never the app's.
    assert.equal(spec.env.VARIC_HOST_TOKEN, minted[0]);
    assert.ok(!JSON.stringify(spec).includes(HOST_TOKEN), 'the app\'s host token reached the box agent');
    assert.ok(!JSON.stringify(spec.env).includes('PLANTED'));
    // The token is in that env and nowhere else: not argv, not a log line.
    assert.ok(!spec.args.join(' ').includes(minted[0]));
    assert.ok(!ctx.logs.join('\n').includes('vbh_'));
  } finally { await server.close(); }
});

test('the runtime store is one per machine, per platform', () => {
  assert.equal(children.runtimeStore({ HOME: '/Users/a' }, 'darwin'), '/Users/a/Library/Application Support/varic-runtimes');
  assert.equal(children.runtimeStore({ HOME: '/home/a' }, 'linux'), '/home/a/.local/share/varic-runtimes');
  assert.equal(children.miseBin(false, 'darwin'), path.resolve(__dirname, '..', 'build', 'mise', 'mise'));
  assert.equal(children.miseBin(false, 'win32'), path.resolve(__dirname, '..', 'build', 'mise', 'mise.exe'));
});

test('a server that answers with the app\'s own token gets no agent, and the token is not logged', async () => {
  for (const token of [HOST_TOKEN, '', undefined]) {
    const { ctx, server } = await started({
      'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: () => [200, [{ box_id: 9, token }]],
    });
    try {
      assert.deepEqual(await django.afterStart(ctx), { ok: true }, 'the app still starts');
      assert.deepEqual(ctx.supervisor.added, []);
      assert.ok(ctx.logs.some((l) => /setup on this computer is not available.*token of its own/.test(l)));
      assert.ok(!ctx.logs.join('\n').includes(HOST_TOKEN));
    } finally { await server.close(); }
  }
  assert.throws(() => children.boxSpec({ env: {}, python: 'p', servicesDir: '/s', appDir: '/a', port: 1, boxToken: HOST_TOKEN, hostToken: HOST_TOKEN }), /token of its own/);
});

test('no box route, or no box yet: the app starts, with no agent and one line in the log', async () => {
  const none = await started({ 'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: () => [200, []] });
  const old = await started({ 'GET /': () => [200, UI], [PROJECTS]: () => [200, []] });
  try {
    assert.deepEqual(await django.afterStart(none.ctx), { ok: true });
    assert.deepEqual(none.ctx.supervisor.added, []);
    assert.deepEqual(none.ctx.logs.filter((l) => l.includes('setup on this computer')), []);
    assert.deepEqual(await django.afterStart(old.ctx), { ok: true });
    assert.deepEqual(old.ctx.supervisor.added, []);
    assert.ok(old.ctx.logs.some((l) => l.includes('setup on this computer is not available') && l.includes('HTTP 404')));
  } finally { await none.server.close(); await old.server.close(); }
});

test('a live agent is never given a second token; one that exits is replaced on its own, with a new token', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const { minted, route } = minting();
  const { ctx, server } = await started({ 'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: route });
  const { supervisor, agents } = realSupervisor();
  ctx.supervisor = supervisor;
  try {
    assert.deepEqual(await django.afterStart(ctx), { ok: true });
    assert.equal(supervisor.snapshot().runners['box:9'].status, 'up');
    assert.equal(await children.ensureBox(ctx, 'python'), true);
    assert.equal(await children.ensureBox(ctx, 'python'), true);
    assert.equal(minted.length, 1, 'asking again would end the live agent\'s token');
    assert.equal(agents().length, 1);

    agents()[0].emit('exit', 1, null);
    t.mock.timers.tick(999);
    assert.equal(supervisor.snapshot().runners['box:9'].status, 'exited');
    t.mock.timers.tick(1);
    await until(() => agents().length === 2);
    assert.deepEqual(minted, ['vbh_BOX1', 'vbh_BOX2']);
    assert.equal(agents()[1].env.VARIC_HOST_TOKEN, 'vbh_BOX2');
    assert.equal(supervisor.snapshot().runners['box:9'].status, 'up');
    assert.deepEqual(Object.keys(supervisor.snapshot().runners), ['box:9'], 'one entry, not one per restart');

    // Dying again at once waits twice as long.
    agents()[1].emit('exit', 1, null);
    t.mock.timers.tick(1999);
    assert.equal(supervisor.snapshot().runners['box:9'].status, 'exited');
    t.mock.timers.tick(1);
    await until(() => agents().length === 3);
  } finally { await supervisor.stop(); await server.close(); }
});

test('a workspace created while the app is open gets its own agent, and the first keeps its own', async () => {
  const boxes = [9];
  const { minted, route } = minting(boxes);
  const { ctx, server } = await started({ 'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: route });
  const { supervisor, agents } = realSupervisor();
  ctx.supervisor = supervisor;
  try {
    assert.deepEqual(await django.afterStart(ctx), { ok: true });
    boxes.push(10);
    assert.deepEqual(await Promise.all([django.ipc.workspaceCreated(ctx), django.ipc.workspaceCreated(ctx)]), [{ ok: true }, { ok: true }]);
    assert.deepEqual(Object.keys(supervisor.snapshot().runners), ['box:9', 'box:10']);
    assert.deepEqual(agents().map((a) => a.env.VARIC_HOST_TOKEN), minted);
    assert.equal(agents().length, 2, 'one agent each');
    assert.equal(agents()[0].killedWith, undefined);
    assert.notEqual(agents()[0].env.VARIC_WORKSPACE_ROOT, agents()[1].env.VARIC_WORKSPACE_ROOT);
    await supervisor.stop();
    assert.deepEqual(agents().map((a) => a.killedWith), ['SIGTERM', 'SIGTERM']);
    await ticks();
    assert.equal(agents().length, 2, 'a stop is not a death');
  } finally { await supervisor.stop(); await server.close(); }
});

test('a stop while the server is handing out tokens: no agent is started behind it', async () => {
  const { supervisor, agents } = realSupervisor();
  const { route } = minting();
  const { ctx, server } = await started({ [BOX]: (...asked) => { supervisor.stop(); return route(...asked); } });
  ctx.supervisor = supervisor;
  try {
    assert.equal(await children.ensureBox(ctx, 'python'), false);
    assert.equal(agents().length, 0);
  } finally { await server.close(); }
});

test('two starts at once ask for one token and start one agent', async () => {
  const { minted, route } = minting();
  const { ctx, server } = await started({ 'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: route });
  const { supervisor, agents } = realSupervisor();
  ctx.supervisor = supervisor;
  try {
    await Promise.all([children.ensureBox(ctx, 'python'), children.ensureBox(ctx, 'python')]);
    assert.equal(minted.length, 1);
    assert.equal(agents().length, 1);
  } finally { await supervisor.stop(); await server.close(); }
});

test('the server dying stops the box agent with the runners, and a stop takes it down too', async () => {
  const { route } = minting();
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-repo-'));
  const routes = { 'GET /': () => [200, UI], [PROJECTS]: () => [200, [{ id: 3, repo_path: repo, runner_token: 'rt-3' }]], [BOX]: route };
  const died = await started(routes);
  const stopped = await started(routes);
  try {
    let { supervisor, procs, agents } = realSupervisor();
    died.ctx.supervisor = supervisor;
    assert.deepEqual(await django.afterStart(died.ctx), { ok: true });
    assert.deepEqual(Object.keys(supervisor.snapshot().runners), ['3', 'box:9']);
    procs[0].emit('exit', null, 'SIGKILL');
    await ticks();
    assert.equal(agents()[0].killedWith, 'SIGTERM', 'an agent must not go on polling a dead server');
    assert.equal(supervisor.snapshot().runners['box:9'].status, 'down');
    assert.match(shown(died.ctx.win), /stopped unexpectedly/);

    ({ supervisor, procs, agents } = realSupervisor());
    stopped.ctx.supervisor = supervisor;
    assert.deepEqual(await django.afterStart(stopped.ctx), { ok: true });
    await supervisor.stop();
    assert.equal(agents()[0].killedWith, 'SIGTERM');
    assert.equal(procs.indexOf(agents()[0]), 2, 'started after the runners');
  } finally { await died.server.close(); await stopped.server.close(); }
});

function gitRepo() {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-repo-'));
  require('child_process').execFileSync('git', ['init', '-q', repo], { env: { PATH: process.env.PATH, HOME: repo, GIT_CONFIG_NOSYSTEM: '1' } });
  return repo;
}

test('add-project: how the project pays for Claude goes to the server, its key is stored and never logged, and the first project starts the agent', async () => {
  const repo = gitRepo();
  const { minted, route } = minting();
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    'PUT /api/devtools/projects/7/credentials/': () => [200, { anthropic_set: true, subscription_set: false }],
    [PROJECTS]: () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
    [BOX]: route,
  });
  try {
    const res = await django.ipc.addProject(ctx, { name: 'p', folderPath: repo, model_access: 'api_key', anthropic_key: ' sk-ant-PROJECT ' });
    assert.deepEqual(res, { ok: true, project: { id: 7, name: 'p' }, warning: undefined, warning_kind: undefined });
    const create = server.seen.find((r) => r.method === 'POST' && r.url === '/api/devtools/projects/');
    assert.deepEqual(JSON.parse(create.body), { name: 'p', repo_path: repo, model_access: 'api_key' });
    assert.deepEqual(JSON.parse(server.seen.find((r) => r.method === 'PUT').body), { anthropic_key: 'sk-ant-PROJECT' });
    assert.deepEqual(ctx.supervisor.added.map((a) => a.id), [7, 'box:9']);
    assert.equal(minted.length, 1);
    assert.ok(!ctx.logs.join('\n').includes('sk-ant-'));
    assert.ok(!JSON.stringify(ctx.supervisor.added.map((a) => a.spec)).includes('sk-ant-PROJECT'), 'the key is the server\'s to hand out, per job');
  } finally { await server.close(); }
});

test('add-project: a key the server did not store is a warning naming the key, never a silent success', async () => {
  const repo = gitRepo();
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    'PUT /api/devtools/projects/7/credentials/': () => [200, { anthropic_set: false }],
    [PROJECTS]: () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
  });
  try {
    const res = await django.ipc.addProject(ctx, { folderPath: repo, model_access: 'api_key', anthropic_key: 'sk-ant-PROJECT' });
    assert.equal(res.ok, true);
    assert.match(res.warning, /^Project created, but its Anthropic API key was not saved \(The key was not saved: the local server did not store it\.\)\. Add the key again from the project\.$/);
    assert.ok(!res.warning.includes('sk-ant-'));
    assert.equal(res.warning_kind, 'credential', 'the page opens AI providers for this one');
  } finally { await server.close(); }
});

test('add-project: a runner that did not start is a warning of its own kind, with no page to fix it on', async () => {
  const repo = gitRepo();
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    [PROJECTS]: () => [200, []],
  });
  try {
    const res = await django.ipc.addProject(ctx, { name: 'p', folderPath: repo });
    assert.equal(res.ok, true);
    assert.match(res.warning, /^Project created, but its runner could not be started \(.+\)\. Restart Varic to start it\.$/);
    assert.equal(res.warning_kind, 'runner');
  } finally { await server.close(); }
});

test('add-project with no choice named sends none: the server keeps its own default', async () => {
  const repo = gitRepo();
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    [PROJECTS]: () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
  });
  try {
    await django.ipc.addProject(ctx, { folderPath: repo });
    const create = server.seen.find((r) => r.method === 'POST' && r.url === '/api/devtools/projects/');
    assert.ok(!('model_access' in JSON.parse(create.body)));
    assert.equal(server.seen.filter((r) => r.method === 'PUT').length, 0);
  } finally { await server.close(); }
});

test('a fresh install: no workspace at start, so no agent — the window\'s sign-in makes one, and the agent starts then', async () => {
  // The server's answer before and after the sign-in that makes the workspace (and "This
  // computer" with it). Without this, an agent with no project could not run until a restart.
  let signedIn = false;
  const minted = [];
  const box = (req) => {
    if (req.headers['x-varic-host-token'] !== HOST_TOKEN) return [403, { detail: 'Forbidden' }];
    if (!signedIn) return [200, []];
    minted.push(`vbh_BOX${minted.length + 1}`);
    return [200, [{ box_id: 9, token: minted[minted.length - 1] }]];
  };
  const signIn = (req) => { const out = signInOk(req); signedIn = out[0] === 200; return out; };
  const { ctx, server } = await started({
    'GET /': () => [200, UI], [PROJECTS]: () => [200, []], [BOX]: box,
    'POST /api/devtools/auth/local-session/': signIn,
  });
  try {
    assert.deepEqual(await django.afterStart(ctx), { ok: true });
    assert.deepEqual(ctx.supervisor.added, [], 'no workspace yet, so no box');
    await django.loadUi(ctx);
    await ticks();
    assert.deepEqual(ctx.supervisor.added.map((a) => a.id), ['box:9']);
    assert.deepEqual(minted, ['vbh_BOX1']);
  } finally { await server.close(); }
});
