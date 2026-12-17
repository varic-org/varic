const { test } = require('node:test');
const assert = require('node:assert');
const path = require('path');
const Module = require('module');
const { GONE, SUBSCRIBERS, SURFACE, loadPreload, channelsOf } = require('./preload_kit');

// Run preload.js against a fake `electron`: contextBridge records what surface
// it exposes; ipcRenderer.invoke records the channel each method targets. No
// Electron, no main process — just verify the bridge wiring.
function loadPreloadSurface() {
  let exposed = null;
  const fakeElectron = {
    contextBridge: {
      exposeInMainWorld: (_name, api) => { exposed = api; },
    },
    ipcRenderer: {
      invoke: (channel, payload) => Promise.resolve({ channel, payload }),
      on: () => {},
    },
  };

  const origLoad = Module._load;
  Module._load = (request, parent, isMain) =>
    request === 'electron' ? fakeElectron : origLoad(request, parent, isMain);
  try {
    const p = path.join(__dirname, '..', 'preload.js');
    delete require.cache[require.resolve(p)];
    require(p);
  } finally {
    Module._load = origLoad;
  }
  return exposed;
}

test('preload exposes addProject wired to add-project', async () => {
  const api = loadPreloadSurface();
  assert.equal(typeof api.addProject, 'function');
  const r = await api.addProject({ name: 'X', intelligence_level: 'medium' });
  assert.equal(r.channel, 'add-project');
  assert.deepEqual(r.payload, { name: 'X', intelligence_level: 'medium' });
});

test('preload exposes initGitRepo wired to init-git-repo', async () => {
  const api = loadPreloadSurface();
  assert.equal(typeof api.initGitRepo, 'function');
  const r = await api.initGitRepo('/x/proj');
  assert.equal(r.channel, 'init-git-repo');
  assert.equal(r.payload, '/x/proj');
});

test('preload keeps the core surface (start, status, getConfig)', () => {
  const api = loadPreloadSurface();
  for (const m of ['start', 'stop', 'restart', 'status', 'getConfig', 'onLog', 'onStatus']) {
    assert.equal(typeof api[m], 'function', `missing ${m}`);
  }
});

test('preload exposes the debug observability surface', () => {
  const api = loadPreloadSurface();
  for (const m of ['recentLogs', 'setDebug', 'revealLogFile']) {
    assert.equal(typeof api[m], 'function', `missing ${m}`);
  }
});

test('preload exposes getLogBundle wired to get-log-bundle', async () => {
  const api = loadPreloadSurface();
  assert.equal(typeof api.getLogBundle, 'function');
  const r = await api.getLogBundle();
  assert.equal(r.channel, 'get-log-bundle');
});

// Richer fake: records on/removeListener calls so we can assert subscribe/unsubscribe.
function loadPreloadWithListenerSpy(overrides = {}) {
  const calls = { on: [], removeListener: [] };
  let exposed = null;
  const fakeElectron = {
    contextBridge: { exposeInMainWorld: (_name, api) => { exposed = api; } },
    ipcRenderer: {
      invoke: (channel, payload) => Promise.resolve({ channel, payload }),
      on: (channel, handler) => { calls.on.push({ channel, handler }); },
      removeListener: (channel, handler) => { calls.removeListener.push({ channel, handler }); },
      // Absent by default, which is how the startup read behaves against an older
      // main process: preload's catch swallows it and the page keeps its own palette.
      ...overrides,
    },
  };
  const origLoad = Module._load;
  Module._load = (request, parent, isMain) =>
    request === 'electron' ? fakeElectron : origLoad(request, parent, isMain);
  try {
    const p = path.join(__dirname, '..', 'preload.js');
    delete require.cache[require.resolve(p)];
    require(p);
  } finally {
    Module._load = origLoad;
  }
  return { api: exposed, calls };
}

test('onLog returns an unsubscribe fn that removes the listener', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  const unsub = api.onLog(() => {});
  assert.equal(typeof unsub, 'function', 'onLog returns a function');
  // Filtered by channel, not by total count: preload also subscribes to 'palette'
  // at module load, and this test is about onLog's own listener — not about how
  // many unrelated channels the bridge happens to watch.
  const on = calls.on.filter((c) => c.channel === 'log');
  assert.equal(on.length, 1);
  unsub();
  const off = calls.removeListener.filter((c) => c.channel === 'log');
  assert.equal(off.length, 1);
  // Same handler registered is the one removed (no leak).
  assert.equal(off[0].handler, on[0].handler);
});

test('onStatus returns an unsubscribe fn that removes the listener', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  const unsub = api.onStatus(() => {});
  assert.equal(typeof unsub, 'function');
  unsub();
  assert.equal(calls.removeListener[0].channel, 'status');
});

test('preload exposes getUiUpdate wired to get-ui-update', async () => {
  const api = loadPreloadSurface();
  assert.equal(typeof api.getUiUpdate, 'function');
  const r = await api.getUiUpdate();
  assert.equal(r.channel, 'get-ui-update');
});

test('onUiUpdate returns an unsubscribe fn that removes the listener (no leak)', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  const unsub = api.onUiUpdate(() => {});
  assert.equal(typeof unsub, 'function', 'onUiUpdate returns a function');
  const on = calls.on.filter((c) => c.channel === 'ui-update-ready');
  assert.equal(on.length, 1);
  unsub();
  const off = calls.removeListener.filter((c) => c.channel === 'ui-update-ready');
  assert.equal(off.length, 1);
  assert.equal(off[0].handler, on[0].handler);
});

// The header mounts on every page, and each mount subscribed again with nothing to take it
// back: eleven listeners on one channel, and Node's MaxListenersExceededWarning in the log.
test('onShellUpdate returns an unsubscribe fn that removes the listener (no leak)', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  const seen = [];
  const unsub = api.onShellUpdate((info) => seen.push(info));
  assert.equal(typeof unsub, 'function', 'onShellUpdate returns a function');
  const on = calls.on.filter((c) => c.channel === 'shell-update-available');
  assert.equal(on.length, 1);
  on[0].handler({ sender: 'ipc' }, { version: '9.9.9' });
  assert.deepEqual(seen, [{ version: '9.9.9' }]);
  unsub();
  const off = calls.removeListener.filter((c) => c.channel === 'shell-update-available');
  assert.equal(off.length, 1);
  assert.equal(off[0].handler, on[0].handler);
});

// A server deployed while the app is open: its new version reaches the chip, About and the
// behind strip without a relaunch (lib/updates.js SERVER_VERSION_CHANNEL).
test('onServerVersion hands on the version main pushes', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  const seen = [];
  api.onServerVersion((facts) => seen.push(facts));
  const on = calls.on.filter((c) => c.channel === require('../lib/updates').SERVER_VERSION_CHANNEL);
  assert.equal(on.length, 1);
  on[0].handler({ sender: 'ipc' }, { version: '1.0.21' });
  assert.deepEqual(seen, [{ version: '1.0.21' }]);
});

test('every subscription the page is offered can be taken back', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  for (const name of SUBSCRIBERS) {
    const before = calls.on.length;
    const unsub = api[name](() => {});
    assert.equal(typeof unsub, 'function', `${name} returns no unsubscribe`);
    const added = calls.on.slice(before);
    assert.equal(added.length, 1, `${name} adds one listener`);
    unsub();
    const removed = calls.removeListener[calls.removeListener.length - 1];
    assert.deepEqual([removed.channel, removed.handler], [added[0].channel, added[0].handler], name);
  }
});

// The desktop-only colour theme. The whole feature lives in main + preload, so the
// bridge test is the only place it can be checked without launching Electron.
test('preload subscribes to the palette push and stamps data-palette', () => {
  const { calls } = loadPreloadWithListenerSpy();
  const on = calls.on.filter((c) => c.channel === 'palette');
  assert.equal(on.length, 1, 'exactly one palette listener');

  // Simulate the View menu pushing a choice, with a stand-in <html>.
  const attrs = {};
  global.document = { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } };
  try {
    on[0].handler({}, 'iris');
    assert.equal(attrs['data-palette'], 'iris');
    // A missing/blank palette must leave the attribute alone — an empty value is no
    // palette the design system knows, so stamping one would drop the page to Classic.
    on[0].handler({}, '');
    assert.equal(attrs['data-palette'], 'iris');
  } finally {
    delete global.document;
  }
});

// The startup stamp is the half of the theme that has no second chance: miss it and
// the stored choice is silently dropped until the next menu click. It was written
// assuming <html> exists when preload runs, which is not guaranteed.
test('preload defers the startup palette stamp when <html> does not exist yet', () => {
  const attrs = {};
  let deferred = null;
  global.document = {
    documentElement: null, // the parser has not reached <html> yet
    addEventListener: (evt, cb) => { if (evt === 'DOMContentLoaded') deferred = cb; },
  };
  try {
    loadPreloadWithListenerSpy({ sendSync: () => 'iris' });
    assert.ok(deferred, 'a DOMContentLoaded fallback was registered');
    // …and once the document is ready, the stored palette still lands.
    global.document.documentElement = { setAttribute: (k, v) => { attrs[k] = v; } };
    deferred();
    assert.equal(attrs['data-palette'], 'iris');
  } finally {
    delete global.document;
  }
});

// ── the whole surface ─────────────────────────────────────────────────────────
// test/preload_kit.js holds it, written out; test/main_surface.test.js holds main.js to it.
const sorted = (list) => [...list].sort();

test('the page is offered exactly this surface, each method on its channel', async () => {
  const api = loadPreload();
  assert.deepEqual(sorted(Object.keys(api)), sorted([...Object.keys(SURFACE), ...SUBSCRIBERS, 'backend']));
  assert.deepEqual(await channelsOf(api), SURFACE);
  assert.deepEqual(await api.projectDeleted(7), { channel: 'project-deleted', payload: { projectId: 7 } });
  assert.deepEqual(await api.setProjectToken(7, 't'), { channel: 'set-project-token', payload: { projectId: 7, oauth_token: 't' } });
  assert.deepEqual(await api.runnerControl(7, 'stop'), { channel: 'runner-control', payload: { projectId: 7, action: 'stop' } });
});

// The page keys "inside the desktop app's own stack" on this value.
test('backend is the constant "django", whatever the process was started with', () => {
  assert.equal(loadPreload().backend, 'django');
  const argv = process.argv;
  process.argv = [...argv, '--varic-backend=orchestrator'];
  try {
    assert.equal(loadPreload().backend, 'django');
  } finally {
    process.argv = argv;
  }
});

test('nothing that sealed a project secret in the shell, or proxied the hosted server, is offered', () => {
  const api = loadPreload();
  for (const name of GONE) assert.equal(name in api, false, `${name} is offered again`);
});

// Cloud projects (lib/cloudview.js). The page asks main for the hosted rows and for the hosted
// UI at a PATH; main holds the hosted address and the hosted sign-in.
test('cloudProjects passes nothing; openCloud passes the path and nothing else', async () => {
  const api = loadPreload();
  assert.deepEqual(await api.cloudProjects('https://evil.com'), { channel: 'cloud-projects', payload: undefined });
  assert.deepEqual(await api.openCloud('/devtools?project_id=3', 'https://evil.com'), { channel: 'open-cloud', payload: { path: '/devtools?project_id=3' } });
});

// The page names a KIND of hosted read; main holds the table of paths (test/cloudread.test.js).
test('cloudRead passes the kind, an id and a cursor, and nothing else', async () => {
  const api = loadPreload();
  assert.deepEqual(await api.cloudRead('agents'), { channel: 'cloud-read', payload: { kind: 'agents', id: undefined, after: undefined } });
  assert.deepEqual(await api.cloudRead('messages', 'c1'), { channel: 'cloud-read', payload: { kind: 'messages', id: 'c1', after: undefined } });
  assert.deepEqual(await api.cloudRead('endpointRun', 'r1', 4, '/api/devtools/members/'), { channel: 'cloud-read', payload: { kind: 'endpointRun', id: 'r1', after: 4 } });
});

// A change to a cloud project is handed to main as it was asked; main decides what it may be
// (test/cloudwrite.test.js). The bridge adds nothing and passes no second argument.
test('cloudProjectWrite passes the change and nothing else', async () => {
  const api = loadPreload();
  assert.deepEqual(await api.cloudProjectWrite({ action: 'delete', id: 3 }, 'https://evil.com'),
    { channel: 'cloud-project-write', payload: { action: 'delete', id: 3 } });
});

// The hosted sign-in is main's. The page may ask who it is and may end it; it passes nothing,
// so it cannot name a server, a user or a cookie.
test('cloudAccount and cloudSignOut pass nothing', async () => {
  const api = loadPreload();
  assert.deepEqual(await api.cloudAccount('https://evil.com'), { channel: 'cloud-account', payload: undefined });
  assert.deepEqual(await api.cloudSignOut({ all: true }), { channel: 'cloud-sign-out', payload: undefined });
});

test('onCloudChanged subscribes, hands the page no payload, and returns an unsubscribe', () => {
  const { api, calls } = loadPreloadWithListenerSpy();
  const seen = [];
  const unsub = api.onCloudChanged((...args) => seen.push(args));
  const on = calls.on.filter((c) => c.channel === 'cloud-changed');
  assert.equal(on.length, 1);
  on[0].handler({ sender: 'ipc' }, { cookie: 'x' });
  assert.deepEqual(seen, [[]], 'nothing main sends on this channel reaches the page');
  unsub();
  const off = calls.removeListener.filter((c) => c.channel === 'cloud-changed');
  assert.equal(off.length, 1);
  assert.equal(off[0].handler, on[0].handler);
});
