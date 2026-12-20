// The WIRING half of varic:// — every route the OS can deliver a link down, driven against
// a fake Electron `app`. Deliberately not an integration test: registering the scheme for
// real calls LSSetDefaultHandler and would repoint varic:// on whatever machine ran the
// suite, which a unit test has no business doing.
const { test } = require('node:test');
const assert = require('node:assert');
const { installDeepLinks } = require('../lib/deeplink');

// A fake `app` recording what was registered, plus a hand-fired event bus.
function fakeApp({ lock = true, ready = true } = {}) {
  const handlers = {};
  return {
    registered: [],
    emitted: [],
    setAsDefaultProtocolClient(...args) { this.registered.push(args); return true; },
    requestSingleInstanceLock: () => lock,
    isReady: () => ready,
    on(event, fn) { handlers[event] = fn; },
    fire(event, ...args) { if (handlers[event]) handlers[event](...args); },
    has(event) { return Boolean(handlers[event]); },
  };
}

// navigate() returns whether there was a page to navigate; false is the park signal.
function harness(opts = {}) {
  const app = fakeApp(opts);
  const navigated = [];
  const shown = [];
  const connected = [];
  const answered = [];
  let hasPage = opts.hasPage !== false;
  const links = installDeepLinks({
    app,
    argv: opts.argv || ['/path/varic'],
    execPath: '/path/electron',
    defaultApp: opts.defaultApp || false,
    ...(opts.scheme ? { scheme: opts.scheme } : {}),
    resolve: (p) => `/resolved${p}`,
    navigate: (dest) => { if (!hasPage) return false; navigated.push(dest); return true; },
    showWindow: () => shown.push(true),
    github: (answer) => answered.push(answer),
    connect: (server, workspace) => connected.push(workspace ? [server, workspace] : server),
  });
  return { app, links, navigated, shown, connected, answered, setPage: (v) => { hasPage = v; } };
}

// ── registration ─────────────────────────────────────────────────────────────

test('a packaged build registers the bare scheme', () => {
  const { app } = harness();
  assert.deepEqual(app.registered, [['varic']]);
});

test('a dev build registers the argv that re-launches THIS project', () => {
  // Registering bare execPath in dev hands every varic:// link to a stray electron binary.
  const { app } = harness({ defaultApp: true, argv: ['/path/electron', 'apps/desktop'] });
  assert.deepEqual(app.registered, [['varic', '/path/electron', ['/resolvedapps/desktop']]]);
});

test('a lane build registers its own scheme and routes only its own links', () => {
  const h = harness({ scheme: 'varic-uat' });
  assert.deepEqual(h.app.registered, [['varic-uat']]);
  h.app.fire('open-url', { preventDefault() {} }, 'varic://open?project_id=5');
  h.app.fire('open-url', { preventDefault() {} }, 'varic-uat://open?project_id=6');
  assert.deepEqual(h.navigated, ['/devtools?project_id=6']);
});

// ── the single-instance contract ─────────────────────────────────────────────

test('the lock winner listens for second-instance; the loser is told it lost', () => {
  const won = harness({ lock: true });
  assert.equal(won.links.isPrimary, true);
  assert.ok(won.app.has('second-instance'));

  const lost = harness({ lock: false });
  assert.equal(lost.links.isPrimary, false);
  // Nothing is parked and no second-instance listener is added — this process is going away.
  assert.equal(lost.app.has('second-instance'), false);
});

test('a second launch routes its link into the running window and surfaces it', () => {
  const h = harness({ lock: true });
  h.app.fire('second-instance', {}, ['/path/varic', 'varic://open?project_id=5&tab=chat']);
  assert.deepEqual(h.navigated, ['/devtools?project_id=5&tab=chat']);
  assert.equal(h.shown.length, 1, 'the window must come forward, not just navigate');
});

// ── macOS delivery ───────────────────────────────────────────────────────────

test('open-url navigates and prevents the default handling', () => {
  const h = harness();
  let prevented = false;
  h.app.fire('open-url', { preventDefault: () => { prevented = true; } }, 'varic://open?project_id=2');
  assert.equal(prevented, true);
  assert.deepEqual(h.navigated, ['/devtools?project_id=2']);
});

test('open-url BEFORE ready parks instead of touching a window that cannot exist', () => {
  // BrowserWindow throws before ready, so showWindow must not be called; the link waits.
  const h = harness({ ready: false, hasPage: false });
  h.app.fire('open-url', { preventDefault() {} }, 'varic://open?project_id=8');
  assert.equal(h.shown.length, 0);
  assert.deepEqual(h.navigated, []);
  h.setPage(true);
  assert.equal(h.links.drain(), true);
  assert.deepEqual(h.navigated, ['/devtools?project_id=8']);
});

// ── cold start + draining ────────────────────────────────────────────────────

test('a cold start finds the link in its own argv and parks it for the first load', () => {
  const h = harness({ argv: ['/path/varic', 'varic://open?project_id=4&tab=workflows'], hasPage: false });
  assert.deepEqual(h.navigated, [], 'nothing is loaded yet');
  h.setPage(true);
  h.links.drain();
  assert.deepEqual(h.navigated, ['/devtools?project_id=4&tab=workflows']);
});

test('draining twice delivers once — the slot is emptied before navigating', () => {
  // did-finish-load fires again as a RESULT of the navigation; a slot emptied afterwards
  // would send the app round the same loop forever.
  const h = harness({ argv: ['/path/varic', 'varic://open?project_id=4'], hasPage: false });
  h.setPage(true);
  assert.equal(h.links.drain(), true);
  assert.equal(h.links.drain(), false);
  assert.deepEqual(h.navigated, ['/devtools?project_id=4']);
});

test('a load with nowhere to navigate keeps the link parked for the load that follows', () => {
  // The app shows a page of its own (the starting page) before the UI:
  // that page finishing must not use the link up.
  const h = harness({ argv: ['/path/varic', 'varic://open?project_id=4'], hasPage: false });
  assert.equal(h.links.drain(), false);
  assert.deepEqual(h.navigated, []);
  h.setPage(true);
  assert.equal(h.links.drain(), true);
  assert.equal(h.links.drain(), false);
  assert.deepEqual(h.navigated, ['/devtools?project_id=4']);
});

test('an ordinary launch parks nothing', () => {
  const h = harness({ argv: ['/path/varic', '--no-sandbox'] });
  assert.equal(h.links.drain(), false);
  assert.deepEqual(h.navigated, []);
});

test('a hostile link is dropped rather than parked', () => {
  const h = harness({ hasPage: false });
  h.app.fire('open-url', { preventDefault() {} }, 'varic://delete?project_id=1');
  h.setPage(true);
  assert.equal(h.links.drain(), false, 'a refused link must not linger in the slot');
  assert.deepEqual(h.navigated, []);
});

// ── connect ──────────────────────────────────────────────────────────────────

test('a connect link is asked at once, even while nothing may be navigated (signed out)', () => {
  // navigate() answering false is the sign-in gate holding `open` links; connect never waits on it.
  const h = harness({ hasPage: false });
  h.app.fire('open-url', { preventDefault() {} }, 'varic://connect?server=https://varic.acme.com');
  assert.deepEqual(h.connected, ['https://varic.acme.com']);
  assert.equal(h.links.drain(), false, 'nothing parked for the page');
  h.app.fire('second-instance', {}, ['/path/varic', 'varic://connect?server=https://b.example']);
  assert.deepEqual(h.connected, ['https://varic.acme.com', 'https://b.example']);
});

test('a connect link before ready, or in a cold start\'s argv, waits for ready() and is asked once', () => {
  const early = harness({ ready: false });
  early.app.fire('open-url', { preventDefault() {} }, 'varic://connect?server=https://varic.acme.com');
  assert.deepEqual(early.connected, []);
  early.links.ready();
  early.links.ready();
  assert.deepEqual(early.connected, ['https://varic.acme.com']);

  const cold = harness({ ready: false, argv: ['/path/varic', 'varic://connect?server=https://c.example'] });
  assert.deepEqual(cold.connected, []);
  cold.links.ready();
  assert.deepEqual(cold.connected, ['https://c.example']);
});

test('the workspace a connect link names goes with it, at once or held', () => {
  const h = harness();
  h.app.fire('open-url', { preventDefault() {} }, 'varic://connect?server=https://a.example&workspace=12');
  const cold = harness({ ready: false, argv: ['/path/varic', 'varic://connect?server=https://a.example&workspace=12'] });
  cold.links.ready();
  assert.deepEqual([h.connected, cold.connected], [[['https://a.example', 12]], [['https://a.example', 12]]]);
});

test('a confirmed switch drops every held link', () => {
  const h = harness({ ready: false, hasPage: false, argv: ['/path/varic', 'varic://open?project_id=4'] });
  h.app.fire('open-url', { preventDefault() {} }, 'varic://connect?server=https://varic.acme.com');
  h.links.dropHeld();
  h.setPage(true);
  h.links.ready();
  assert.equal(h.links.drain(), false);
  assert.deepEqual([h.navigated, h.connected], [[], []]);
});

// ── varic://github ───────────────────────────────────────────────────────────

const STATE = 'eyJ1c2VyX2lkIjo3fQ:1abcDE:sig-nature_0123456789';
const GITHUB_LINK = `varic://github?code=abc123&state=${encodeURIComponent(STATE)}`;

test('GitHub\u2019s answer is handed over, navigates nothing and does not raise the window', () => {
  const h = harness();
  h.app.fire('open-url', { preventDefault() {} }, GITHUB_LINK);
  h.app.fire('second-instance', {}, ['/path/varic', GITHUB_LINK]);
  assert.deepEqual(h.answered, [{ state: STATE, code: 'abc123' }, { state: STATE, code: 'abc123' }]);
  assert.deepEqual(h.navigated, []);
  assert.equal(h.shown.length, 0, 'the finish decides when there is something to see');
});

test('one that came before ready, or in a cold start\u2019s argv, waits for ready()', () => {
  const early = harness({ ready: false });
  early.app.fire('open-url', { preventDefault() {} }, GITHUB_LINK);
  const cold = harness({ argv: ['/path/varic', GITHUB_LINK] });
  for (const h of [early, cold]) {
    assert.deepEqual(h.answered, []);
    h.links.ready();
    h.links.ready();
    assert.equal(h.answered.length, 1);
  }
});
