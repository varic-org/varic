// Connecting to a server this computer has not used (lib/server.js `connectTo`): what may be
// connected to, the two orders (a link asks first; the chooser checks first), and one server
// dialog at a time. The shell around it is test/serverchoose.test.js.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const server = require('../lib/server');
const { withOtaUrls } = require('../lib/environments');

const LANE = withOtaUrls('uat', { apiUrl: 'https://app.varic.example', otaBase: 'https://varic.example/desktop', label: 'UAT' });
const ACME = 'https://varic.acme.com';
let n = 0;
// A server never asked before: what a server answered is kept for the launch.
const fresh = () => `https://varic-${(n += 1)}.new.example`;

function base(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-connect-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

/** A /api/version/ that answers with `version`, answers without one (null), or is 'down'. */
const answers = (version) => async () => {
  if (version === 'down') throw new Error('ECONNREFUSED');
  return new Response(JSON.stringify(version ? { version } : {}));
};

/** `log` is every step in order: `fetch <url>` and `dialog <buttons>`. */
function connecting(t, { response = 1, managed = '', version = '1.2.3', packaged = true } = {}) {
  const dir = base(t);
  server.remember(dir, ACME, 'link');
  server.remember(dir, 'https://app.varic.example', 'switch');
  const log = [];
  const asked = [];
  const relaunched = [];
  const fetchFn = answers(version);
  const deps = {
    baseDir: dir,
    server: server.resolve({ baseDir: dir, fallback: LANE, managed, packaged }),
    dialog: { showMessageBox: async (win, opts) => { asked.push(opts || win); log.push(`dialog ${(opts || win).buttons.join('/')}`); return { response }; } },
    win: { id: 'main' },
    relaunch: () => relaunched.push(true),
    fetchFn: (url, opts) => { log.push(`fetch ${url}`); return fetchFn(url, opts); },
  };
  return { dir, log, asked, relaunched, deps };
}

// ── the confirm ─────────────────────────────────────────────────────────────

test('the confirm: native, Cancel the default, the full origin first, and what connecting means', async (t) => {
  const origin = 'https://xn--vric-qoa.new.example';
  const { dir, asked, relaunched, deps } = connecting(t);
  assert.deepEqual(await server.connectTo(origin, { ...deps, via: 'connect' }), { ok: true });
  const [opts] = asked;
  assert.deepEqual(opts.buttons, ['Cancel', 'Connect']);
  assert.equal(opts.defaultId, 0);
  assert.equal(opts.cancelId, 0);
  assert.ok(opts.detail.startsWith(`${origin}\n`), 'the full origin first, punycode as it is');
  assert.match(opts.detail, /talk only to this server/);
  assert.match(opts.detail, /type your password on it/);
  assert.match(opts.detail, /run AI agents on this computer/);
  assert.equal(relaunched.length, 1);
  assert.deepEqual([server.readStore(dir).origin, server.readStore(dir).via], [origin, 'connect']);
});

// ── the two orders ──────────────────────────────────────────────────────────

test('a link asks first: the server is not contacted until the person says Connect', async (t) => {
  const origin = fresh();
  const { log, relaunched, dir, deps } = connecting(t);
  assert.deepEqual(await server.connectTo(origin, { ...deps, askFirst: true }), { ok: true });
  assert.deepEqual(log, ['dialog Cancel/Connect', `fetch ${origin}/api/version/`]);
  assert.equal(relaunched.length, 1);
  assert.equal(server.readStore(dir).origin, origin);
});

test('a link: Cancel contacts nothing and saves nothing', async (t) => {
  const { log, relaunched, dir, deps } = connecting(t, { response: 0 });
  assert.deepEqual(await server.connectTo(fresh(), { ...deps, askFirst: true }), { ok: false, canceled: true });
  assert.deepEqual(log, ['dialog Cancel/Connect']);
  assert.equal(relaunched.length, 0);
  assert.equal(server.readStore(dir).origin, 'https://app.varic.example');
});

// No answer → "Couldn't reach … <host>"; an answer that is not Varic's → "isn't a Varic server".
const why = (version, origin) => (version === 'down' ? `Couldn't reach a Varic server at ${new URL(origin).host}.` : "That address isn't a Varic server.");

test('a link: Connect, then the server does not answer as Varic → said, nothing saved', async (t) => {
  for (const version of ['down', null]) {
    const { relaunched, dir, deps } = connecting(t, { version });
    const origin = fresh();
    const res = await server.connectTo(origin, { ...deps, askFirst: true });
    assert.deepEqual(res, { ok: false, error: why(version, origin) });
    assert.equal(relaunched.length, 0);
    assert.equal(server.readStore(dir).origin, 'https://app.varic.example');
  }
});

test('the chooser checks first: a server that is not up is said before any dialog', async (t) => {
  for (const version of ['down', null]) {
    const { log, asked, deps } = connecting(t, { version });
    const origin = fresh();
    assert.equal((await server.connectTo(origin, deps)).error, why(version, origin));
    assert.deepEqual(asked, []);
    assert.deepEqual(log, [`fetch ${origin}/api/version/`]);
  }
  const { log, deps } = connecting(t);
  const origin = fresh();
  await server.connectTo(origin, deps);
  assert.deepEqual(log, [`fetch ${origin}/api/version/`, 'dialog Cancel/Connect']);
});

test('no longer wanted (the chooser closed while checking): no dialog, nothing saved', async (t) => {
  const { asked, relaunched, deps } = connecting(t);
  assert.deepEqual(await server.connectTo(fresh(), { ...deps, wanted: () => false }), { ok: false, canceled: true });
  assert.deepEqual([asked, relaunched], [[], []]);
});

test('a server that answers, but not as Varic (404, no version, a page): "isn\'t a Varic server"', async (t) => {
  const { deps } = connecting(t);
  for (const reply of [() => new Response('nope', { status: 404 }), () => new Response('<html>'), () => new Response('{"version":"<b>"}')]) {
    assert.equal((await server.connectTo(fresh(), { ...deps, fetchFn: async () => reply() })).error, server.NOT_VARIC);
  }
  for (const reply of [() => new Response('', { status: 503 }), () => { throw new Error('timeout'); }]) {
    const origin = fresh();
    assert.equal((await server.connectTo(origin, { ...deps, fetchFn: async () => reply() })).error, `Couldn't reach a Varic server at ${new URL(origin).host}.`);
  }
});

// ── refused ─────────────────────────────────────────────────────────────────

test('refused, contacting nothing and asking nothing: http to another machine, malformed, overlong, MDM', async (t) => {
  const { asked, relaunched, log, deps } = connecting(t);
  const long = `https://${'a'.repeat(63)}.${'a'.repeat(63)}.${'a'.repeat(63)}.example`;
  for (const raw of ['http://varic.acme.com', 'https://varic.acme.com/login', 'https://Varic.Acme.com', 'javascript:alert(1)', '', long, undefined]) {
    for (const askFirst of [false, true]) {
      assert.match((await server.connectTo(raw, { ...deps, askFirst })).error, /not a Varic server address.*https/, String(raw));
    }
  }
  const managed = connecting(t, { managed: ACME });
  assert.equal((await server.connectTo(fresh(), managed.deps)).error, "Your organisation manages this app's server.");
  assert.deepEqual([log, asked, relaunched, managed.log], [[], [], [], []]);
});

// Any page can fire a link: a packaged app must not be made to probe this computer's ports.
test('this machine: refused by a packaged app (http or https, any spelling); allowed run from source', async (t) => {
  const packaged = connecting(t);
  for (const raw of ['http://localhost:5495', 'https://localhost:5495', 'http://127.0.0.1:8000', 'https://127.0.0.1', 'https://x.localhost', 'http://127.1:80']) {
    assert.match((await server.connectTo(raw, { ...packaged.deps, askFirst: true })).error, /not a Varic server address/, raw);
  }
  assert.deepEqual(packaged.log, []);
  const dev = connecting(t, { packaged: false });
  assert.deepEqual(await server.connectTo('http://localhost:5495', dev.deps), { ok: true });
});

test('the current server is nothing to do; one used before is a Switch, not a Connect', async (t) => {
  const { asked, log, deps } = connecting(t);
  assert.deepEqual(await server.connectTo('https://app.varic.example', deps), { ok: true, current: true });
  assert.deepEqual(await server.connectTo(ACME, { ...deps, askFirst: true }), { ok: true });
  assert.deepEqual(asked.map((o) => o.buttons), [['Cancel', 'Switch']]);
  assert.ok(!log.some((l) => l.startsWith('fetch')), 'a server used before is not checked');
});

// ── one dialog at a time ────────────────────────────────────────────────────

test('serial: a second caller is refused as busy at once, never handed the open dialog\'s answer', async () => {
  const run = server.serial();
  let release;
  const first = run(() => new Promise((r) => { release = r; }));
  assert.equal(run.busy(), true);
  let ran = false;
  assert.deepEqual(await run(async () => { ran = true; return { ok: true }; }), { ok: false, busy: true, error: server.BUSY });
  assert.equal(ran, false);
  release({ ok: false, canceled: true });
  assert.deepEqual(await first, { ok: false, canceled: true });
  assert.equal(run.busy(), false);
  assert.deepEqual(await run(async () => ({ ok: true })), { ok: true });
});

test('the page to reopen: its name encoded or none, and never one that is old or not a name', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-resume-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const at = new Date('2026-01-01T00:00:00Z');
  const soon = new Date(at.getTime() + 60 * 1000);
  const kept = (resume, now = soon) => { server.remember(dir, ACME, 'chooser', at, resume); return server.takeResume(dir, now); };
  assert.equal(kept('a&kind=personal#/../x'), '/workspaces/new?kind=team&name=a%26kind%3Dpersonal%23%2F..%2Fx');
  assert.equal(server.readStore(dir).origin, ACME, 'the choice itself stays');
  assert.equal(kept(''), '/workspaces/new?kind=team');
  assert.equal(kept(undefined), null);
  assert.equal(kept(7), null);
  assert.equal(kept('Acme', new Date(at.getTime() + 11 * 60 * 1000)), null, 'the relaunch never came');
  assert.equal(server.takeResume(dir, soon), null, 'and it is gone');
});
