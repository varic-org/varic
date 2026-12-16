// What the backend's tests share: a fake `migrate`, an HTTP stand-in for the
// server, a recording window, and a host context over a temp dir. No Electron, no Python.
const assert = require('node:assert');
const { EventEmitter } = require('events');
const { PassThrough } = require('stream');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');

const django = require('../lib/backend/django');

const ALLOWED = [
  'DJANGO_SETTINGS_MODULE', 'HOME', 'LANG', 'PATH', 'PYTHONPATH', 'PYTHONPYCACHEPREFIX', 'PYTHONUNBUFFERED', 'TMPDIR',
  'VARIC_DATA_DIR', 'VARIC_FRONTEND_DIST', 'VARIC_HOSTED_MONGODB_DIR', 'VARIC_HOSTED_NODE', 'VARIC_HOSTED_NODE_IS_ELECTRON',
  'VARIC_HOST_TOKEN', 'VARIC_INSTALL_SECRET',
  'VARIC_PORT', 'VARIC_SHELL_VERSION', 'VARIC_UI_CACHE_DIR', 'VARIC_URL', 'VOICE_TOKEN', 'VOICE_TOKEN_ORIGIN',
];
// A developer's shell: none of this may reach the server.
const SHELL = {
  PATH: '/usr/bin:/bin', HOME: '/tmp/somehome', TMPDIR: '/tmp/sometmp', LANG: 'en_US.UTF-8',
  ANTHROPIC_API_KEY: 'sk-ant-SHELL', OPENAI_API_KEY: 'sk-SHELL', SOME_HOST_TOKEN: 'other-host',
  SOME_OAUTH_TOKENS: '{"1":"tok"}', SOME_SESSION: '{"sessionid":"x"}',
  DJANGO_SETTINGS_MODULE: 'config.settings', POSTGRES_PASSWORD: 'pg', LOG_STORE_ROOT: '/elsewhere',
  VARIC_BACKEND_PYTHON: '/venv/bin/python', VARIC_BACKEND: 'django', PYTHONPATH: '/somewhere/else',
  HTTP_PROXY: 'http://proxy', VARIC_INSTALL_SECRET: 'from-the-shell', VARIC_HOST_TOKEN: 'from-the-shell',
  VOICE_TOKEN: 'voice-from-the-shell',
};
const HOST_TOKEN = 'h'.repeat(64);

function fakeSafeStorage(available = true) {
  return {
    isEncryptionAvailable: () => available,
    encryptString: (s) => Buffer.from(`ENC:${s}`, 'utf8'),
    decryptString: (buf) => {
      const s = buf.toString('utf8');
      if (!s.startsWith('ENC:')) throw new Error('bad blob');
      return s.slice(4);
    },
  };
}

function fakeWin() {
  const win = {
    loads: [], cookies: [], removed: [],
    isDestroyed: () => false,
    loadURL: (url) => { win.loads.push(url); return Promise.resolve(); },
    webContents: { session: { cookies: {
      remove: async (url, name) => { win.removed.push([url, name]); },
      set: async (spec) => { win.cookies.push(spec); },
    } } },
  };
  return win;
}

function shown(win) {
  const last = win.loads[win.loads.length - 1] || '';
  return last.startsWith('data:') ? decodeURIComponent(last.slice(last.indexOf(',') + 1)) : last;
}

function fakeSupervisor() {
  return {
    server: Object.assign(new EventEmitter(), { status: 'up', logs: [] }),
    runners: new Map(), added: [],
    addRunner(id, spec) {
      this.added.push({ id, spec });
      const child = Object.assign(new EventEmitter(), { proc: {}, status: 'up', spec });
      this.runners.set(id, child);
      return child;
    },
    async removeRunner(id) { this.runners.delete(id); },
  };
}

function makeCtx(overrides = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-'));
  const appDir = path.join(root, 'varic-desktop-dev-backend-s-000000000000');
  fs.mkdirSync(appDir);
  const ctx = {
    appRoot: path.join(__dirname, '..'),
    appDir,
    uiCacheDir: path.join(appDir, 'ui'),
    apiUrl: 'https://hosted.example.test',
    appVersion: '9.8.7',
    voiceToken: 'voice-BAKED-token',
    voiceTokenOrigin: 'https://hosted.example.test',
    packaged: false,
    safeStorage: fakeSafeStorage(),
    logs: [],
    log: (entry) => ctx.logs.push(entry.line),
    win: fakeWin(),
    supervisor: null,
    runtime: { port: null, token: null, baseUrl: null },
    hostToken: HOST_TOKEN,
    holdingWorkspace: () => 7,
    ...overrides,
  };
  return ctx;
}

// A `migrate` that never touches Python: records how it was started, then exits as told.
function fakeMigrate({ code = 0, stderr = '', hang = false, error = null } = {}) {
  const calls = [];
  const spawnFn = (command, args, opts) => {
    const proc = new EventEmitter();
    proc.stdout = new PassThrough();
    proc.stderr = new PassThrough();
    proc.kill = (sig) => { proc.killedWith = sig; setImmediate(() => proc.emit('close', null, sig)); };
    calls.push({ command, args, opts, proc });
    setImmediate(() => {
      if (error) return proc.emit('error', new Error(error));
      if (stderr) proc.stderr.write(stderr);
      if (!hang) setImmediate(() => proc.emit('close', code, null));
    });
    return proc;
  };
  return { calls, spawnFn };
}

// A stand-in for the backend. `routes` maps "METHOD /path" to (req, body) => [status, json, headers].
async function standIn(routes) {
  const seen = [];
  const server = http.createServer((req, res) => {
    let raw = '';
    req.on('data', (d) => { raw += d; });
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, headers: req.headers, body: raw });
      const handler = routes[`${req.method} ${req.url}`];
      if (!handler) { res.writeHead(404, { 'Content-Type': 'application/json' }); return res.end('{"detail":"Not Found"}'); }
      const [status, body, headers = {}] = handler(req, raw ? JSON.parse(raw) : null);
      res.writeHead(status, { 'Content-Type': typeof body === 'string' ? 'text/html' : 'application/json', ...headers });
      res.end(typeof body === 'string' ? body : JSON.stringify(body));
    });
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  return { seen, port, baseUrl: `http://127.0.0.1:${port}`, close: () => new Promise((r) => { server.closeAllConnections(); server.close(r); }) };
}

const UI = '<html><script>window.__VARIC_API_BASE__="";</script></html>';
const COOKIES = { 'Set-Cookie': ['csrftoken=CSRF1; Path=/; SameSite=Lax', 'sessionid=SESS1; HttpOnly; Path=/; SameSite=Lax'] };
const signInOk = (req) => (req.headers['x-varic-host-token'] === HOST_TOKEN ? [200, { id: 1 }, COOKIES] : [403, { detail: 'Forbidden' }]);

async function prepared(ctx, migrate = fakeMigrate()) {
  const res = await django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn });
  assert.deepEqual(res, { ok: true });
  return migrate;
}

async function started(routes) {
  const ctx = makeCtx();
  await prepared(ctx);
  const server = await standIn(routes);
  ctx.supervisor = fakeSupervisor();
  ctx.runtime = { port: server.port, token: null, baseUrl: server.baseUrl };
  return { ctx, server };
}

module.exports = {
  ALLOWED, COOKIES, HOST_TOKEN, SHELL, UI, fakeMigrate, fakeSafeStorage, fakeSupervisor, fakeWin, makeCtx, prepared, shown, signInOk, standIn, started,
};
