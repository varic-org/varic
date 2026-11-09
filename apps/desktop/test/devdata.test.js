// The profile dir. Three things ride on this one string: dev state never touching the
// installed app's database, the data of an app from before the Django backend (the dir
// WITHOUT `-backend`) never being opened, and — because Electron keys
// requestSingleInstanceLock() on the userData dir — whether a second git worktree's
// dev app opens a window or silently app.quit()s.
const { test } = require('node:test');
const assert = require('node:assert');
const path = require('path');
const fs = require('fs');
const { DEFAULT_DEV_DATA_SUFFIX, BACKEND_SUFFIX, devDataSuffix, devDataDir, applyDevProfile, serverDir, useServerProfile, isServerDir, hasOldProfile } = require('../lib/devdata');

// An upgrade starts fresh: data an older app left in the base dir is never opened, only logged.
test('data left in the base dir by an older app is found, and only named in the log', () => {
  const base = fs.mkdtempSync(path.join(require('os').tmpdir(), 'varic-old-'));
  try {
    fs.writeFileSync(path.join(base, 'server.json'), '{}');
    assert.equal(hasOldProfile(base), false, 'server.json and the lock are the base dir\'s own');
    fs.mkdirSync(path.join(base, 'backend'));
    assert.equal(hasOldProfile(base), true);
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.match(main, /if \(devdata\.hasOldProfile\(BASE_DIR\)\) forwardLog\(\{ stream: 'stderr', line: `server: data from before per-server profiles is in \$\{BASE_DIR\}; it is not opened/);
});

const REAL = path.join('/Users/someone/Library/Application Support', 'varic-desktop');

// A stand-in for Electron's `app`: the two setPath keys main.js writes, recorded.
function fakeApp(userData = REAL) {
  const paths = { userData };
  return {
    isPackaged: false,
    paths,
    getPath: (k) => paths[k],
    setPath: (k, v) => { paths[k] = v; },
  };
}

test('with nothing set the dev dir is the sibling "-dev-backend"', () => {
  assert.equal(devDataDir(REAL, {}), `${REAL}-dev-backend`);
  assert.equal(DEFAULT_DEV_DATA_SUFFIX, '-dev');
});

test('a blank or whitespace-only suffix is the same as unset, never an empty one', () => {
  // An empty suffix would resolve the dev profile ONTO the installed app's own dir,
  // which is the entire failure this redirect exists to prevent.
  for (const raw of ['', '   ', '\t']) {
    assert.equal(devDataDir(REAL, { VARIC_DEV_DATA_SUFFIX: raw }), `${REAL}-dev-backend`);
  }
});

// ── per-worktree profiles ───────────────────────────────────────────────────

test('a suffix gives the worktree its own sibling dir, so its own single-instance lock', () => {
  const a = devDataDir(REAL, { VARIC_DEV_DATA_SUFFIX: '-dev-alpha' });
  const b = devDataDir(REAL, { VARIC_DEV_DATA_SUFFIX: '-dev-beta' });
  assert.equal(a, `${REAL}-dev-alpha-backend`);
  assert.equal(b, `${REAL}-dev-beta-backend`);
  assert.notEqual(a, b);
});

test('the base follows the suffix, and the server profile and its session follow the base', () => {
  const app = fakeApp();
  const env = { VARIC_DEV_DATA_SUFFIX: '-dev-alpha' };
  const base = applyDevProfile({ app, env });
  assert.equal(base, `${REAL}-dev-alpha-backend`);
  assert.equal(app.paths.userData, base, 'the lock is taken on the base');
  const dir = useServerProfile(app, serverDir(base, 'https://varic.acme.com'));
  assert.match(dir, new RegExp(`^${REAL}-dev-alpha-backend-s-[0-9a-f]{12}$`));
  assert.equal(app.paths.userData, dir);
  assert.equal(app.paths.sessionData, path.join(dir, 'session'));
});

// ── one profile per server ──────────────────────────────────────────────────

test('each server has its own profile, the same one every time, beside the base and never in it', () => {
  const base = `${REAL}-backend`;
  const cloud = serverDir(base, 'https://varic.ai');
  const acme = serverDir(base, 'https://varic.acme.com');
  assert.notEqual(cloud, acme);
  assert.equal(serverDir(base, 'https://varic.ai'), cloud);
  for (const dir of [cloud, acme]) {
    assert.equal(path.dirname(dir), path.dirname(base));
    assert.ok(dir.startsWith(`${base}-s-`), dir);
  }
  // What the backend opens (lib/backend/django.js): a server profile, never the base or an older dir.
  assert.ok(isServerDir(cloud) && isServerDir(acme));
  for (const old of [base, `${REAL}-dev-backend`, REAL, `${REAL}-dev`]) assert.equal(isServerDir(old), false, old);
  // No address shapes a path: a hostile origin is a hash like any other.
  assert.match(serverDir(base, 'https://../../etc'), /-s-[0-9a-f]{12}$/);
});

// ── the sanitiser ───────────────────────────────────────────────────────────

test('a suffix carrying a path separator or ".." is REFUSED, never quietly defaulted', () => {
  for (const bad of ['/tmp/elsewhere', '-dev/../..', '..', '-dev/sub', '-dev\\sub', '../evil']) {
    assert.throws(
      () => devDataSuffix({ VARIC_DEV_DATA_SUFFIX: bad }),
      /VARIC_DEV_DATA_SUFFIX/,
      `expected ${JSON.stringify(bad)} to be refused`,
    );
  }
});

test('the refusal names the variable and the value, so the fix is obvious', () => {
  assert.throws(() => applyDevProfile({ app: fakeApp(), env: { VARIC_DEV_DATA_SUFFIX: '/etc' } }), (e) => {
    assert.match(e.message, /VARIC_DEV_DATA_SUFFIX/);
    assert.match(e.message, /"\/etc"/);
    return true;
  });
});

test('a rejected suffix leaves the paths untouched rather than half-applied', () => {
  const app = fakeApp();
  const env = { VARIC_DEV_DATA_SUFFIX: '../boom' };
  assert.throws(() => applyDevProfile({ app, env }));
  assert.equal(app.paths.userData, REAL);
  assert.equal(app.paths.sessionData, undefined);
});

// ── the installed app ──────────────────────────────────────────────────────

test('a packaged build keeps its data beside the plain userData dir, never in it, whatever the env says', () => {
  for (const env of [{}, { VARIC_DEV_DATA_SUFFIX: '-dev-alpha' }, { VARIC_DEV_SHARED_DATA: '1' }]) {
    const app = fakeApp();
    app.isPackaged = true;
    assert.equal(applyDevProfile({ app, env }), `${REAL}-backend`);
    assert.equal(app.paths.userData, `${REAL}-backend`);
  }
});

// The plain dir (and a source run's plain `-dev`) is where an app from before the Django
// backend kept its data. No variable brings this app back onto it.
test('no profile is ever the dir an older app used', () => {
  for (const packaged of [true, false]) {
    for (const env of [{}, { VARIC_DEV_SHARED_DATA: '1' }, { VARIC_BACKEND: 'orchestrator' }, { VARIC_DEV_DATA_SUFFIX: '-dev' }]) {
      const dir = applyDevProfile({ app: fakeApp(), env, packaged });
      assert.ok(dir.endsWith(BACKEND_SUFFIX), dir);
      assert.notEqual(dir, REAL);
      assert.notEqual(dir, `${REAL}-dev`);
    }
  }
});

// ── main.js still calls it, at module scope, before anything derives a path ──

test('main.js applies the dev profile ABOVE the deep-link lock and the APP_DIR derivations', () => {
  const src = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  const apply = src.indexOf('devdata.applyDevProfile(');
  assert.ok(apply > 0, 'main.js must apply the dev profile');
  // The lock is keyed on userData, so requesting it before the redirect would key it
  // on the INSTALLED app's dir and every worktree would collide again.
  assert.ok(apply < src.indexOf('installDeepLinks('), 'the redirect must precede the single-instance lock');
  assert.ok(apply < src.indexOf('const APP_DIR'), 'the redirect must precede anything deriving from userData');
  // The server's own profile comes AFTER the lock (one lock per install, whichever server)
  // and is what APP_DIR is.
  const profile = src.indexOf('devdata.useServerProfile(');
  assert.ok(profile > src.indexOf('installDeepLinks('), 'the server profile must follow the lock');
  assert.ok(src.slice(src.indexOf('const APP_DIR'), profile).length < 20, 'APP_DIR is the server profile');
});

// ── the session dir exists before Chromium wants it ─────────────────────────
// Measured in the real window: on the FIRST launch of a profile the redirected sessionData dir
// did not exist yet when Chromium's network service started, and for that whole run nothing
// it keeps was written — no Cookies file for any session, so a sign-in made on first launch
// was gone at the next one. From the second launch on the dir was there and it worked.
test('the base and the redirected session dir are on disk when they are set', () => {
  const home = fs.mkdtempSync(path.join(require('os').tmpdir(), 'varic-devdata-'));
  try {
    for (const [env, packaged, dir] of [
      [{}, false, 'varic-desktop-dev-backend'],
      [{ VARIC_DEV_DATA_SUFFIX: '-dev-alpha' }, false, 'varic-desktop-dev-alpha-backend'],
      [{}, true, 'varic-desktop-backend'],
    ]) {
      const app = fakeApp(path.join(home, 'varic-desktop'));
      const base = applyDevProfile({ app, env, packaged });
      assert.equal(base, path.join(home, dir));
      assert.equal(fs.statSync(base).isDirectory(), true, 'server.json and the lock live here');
      useServerProfile(app, serverDir(base, 'https://varic.ai'));
      assert.equal(app.paths.sessionData, path.join(serverDir(base, 'https://varic.ai'), 'session'));
      assert.equal(fs.statSync(app.paths.sessionData).isDirectory(), true, dir);
    }
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});
