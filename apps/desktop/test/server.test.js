// Which Varic server the app talks to (lib/server.js): MDM, then the stored choice, then the
// build's default; what a server's address may be; the servers a computer has used; a switch
// that asks natively and relaunches; and the server's own version for the chip.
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

function base(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-server-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}
const store = (dir, data) => fs.writeFileSync(path.join(dir, server.FILE), JSON.stringify(data));

// ── what a server address may be ────────────────────────────────────────────

test('a server is an https origin exactly as written; this machine only when run from source', () => {
  const local = ['http://localhost:5175', 'http://127.0.0.1:5175', 'https://127.0.0.1', 'https://localhost', 'https://a.localhost', 'http://a.localhost:5175'];
  for (const origin of local) {
    // Packaged: never — any web page could have the app probe this computer's ports.
    assert.equal(server.validOrigin(origin), null, origin);
    assert.equal(server.canonical(origin), null, origin);
  }
  assert.equal(server.validOrigin('https://localhost', { local: true }), 'https://localhost');
  assert.equal(server.validOrigin('https://a.localhost', { local: true }), 'https://a.localhost');
  const table = [
    ['https://varic.acme.com', ACME],
    ['https://varic.acme.com:8443', 'https://varic.acme.com:8443'],
    ['https://xn--vric-qoa.example', 'https://xn--vric-qoa.example'],
    ['http://localhost:5175', 'http://localhost:5175'],
    ['http://127.0.0.1:5175', 'http://127.0.0.1:5175'],
    ['https://127.0.0.1', 'https://127.0.0.1'],
    // Never plain http to another machine: the app never talks to one.
    ['http://varic.acme.com', null],
    ['http://192.168.1.20:5175', null],
    // A bare origin: no path, query, fragment, userinfo, trailing slash or other spelling.
    ['https://varic.acme.com/', null],
    ['https://varic.acme.com/login', null],
    ['https://varic.acme.com?x=1', null],
    ['https://varic.acme.com#x', null],
    ['https://u:p@varic.acme.com', null],
    ['https://VARIC.acme.com', null],
    ['https://varic.acme.com:443', null],
    // No IP literal but loopback.
    ['https://10.0.0.5', null],
    ['https://[2001:db8::1]', null],
    ['https://0x7f.1', null],
    // A DNS-shaped host only: no trailing dot (a second profile for the same server), no port 0,
    // no wildcard, empty label, hyphen-edged label or underscore.
    ['https://a.com.', null],
    ['https://a.com:0', null],
    ['https://*', null],
    ['https://*.acme.com', null],
    ['https://a..com', null],
    ['https://-a.com', null],
    ['https://a-.com', null],
    ['https://a_b.com', null],
    ['https://a.com:65536', null],
    ['file:///etc/passwd', null],
    ['javascript:alert(1)', null],
    [`https://${'a'.repeat(190)}.example`, null],
    ['', null], [null, null], [undefined, null], [42, null],
  ];
  for (const [input, want] of table) assert.equal(server.validOrigin(input, { local: true }), want, String(input));
});

test('a packaged app ignores a loopback server.json and an MDM value naming this machine', (t) => {
  const dir = base(t);
  server.remember(dir, 'http://localhost:5495', 'chooser');
  server.remember(dir, ACME, 'link');
  server.remember(dir, 'http://localhost:5495', 'chooser');
  const packaged = server.resolve({ baseDir: dir, fallback: LANE });
  assert.equal(packaged.origin, 'https://app.varic.example');
  assert.deepEqual(server.list(dir, packaged).map((s) => s.origin), ['https://app.varic.example', ACME]);
  const dev = server.resolve({ baseDir: dir, fallback: LANE, packaged: false });
  assert.equal(dev.origin, 'http://localhost:5495');
  assert.equal(server.resolve({ baseDir: dir, fallback: LANE, managed: 'https://localhost' }).origin, null);
});

// ── resolution ──────────────────────────────────────────────────────────────

test('nothing chosen: the build\'s default, its own row whole (its OTA feed included)', (t) => {
  const row = server.resolve({ baseDir: base(t), fallback: LANE });
  assert.equal(row.origin, 'https://app.varic.example');
  assert.equal(row.apiUrl, LANE.apiUrl);
  assert.equal(row.uiManifestUrl, 'https://varic.example/desktop/ui-manifest.json');
  assert.equal(row.downloadPageUrl, 'https://varic.example/desktop/');
  assert.deepEqual([row.isDefault, row.locked, row.via], [true, false, 'default']);
});

test('a stored choice wins over the default, and its updates come from that server', (t) => {
  const dir = base(t);
  server.remember(dir, ACME, 'link');
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  assert.equal(row.origin, ACME);
  assert.equal(row.apiUrl, ACME);
  assert.equal(row.host, 'varic.acme.com');
  assert.equal(row.uiManifestUrl, `${ACME}/desktop/ui-manifest.json`);
  assert.equal(row.shellManifestUrl, `${ACME}/desktop/shell-manifest.json`);
  assert.equal(row.downloadPageUrl, `${ACME}/download`, "that server's own download page");
  assert.deepEqual([row.isDefault, row.locked, row.via], [false, false, 'link']);
  assert.equal(row.defaultOrigin, 'https://app.varic.example');
});

test("a company server's app feed is Varic's release of exactly that server's version", (t) => {
  const dir = base(t);
  server.remember(dir, ACME, 'link');
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  assert.equal(server.shellFeed(row, '0.2.47'), 'https://varic.example/desktop/v/0.2.47/shell-manifest.json');
  assert.equal(server.shellFeed(row, '0.3.0-rc.1'), 'https://varic.example/desktop/v/0.3.0-rc.1/shell-manifest.json');
  for (const v of [null, '', 'latest', '0.2', '../0.2.47', '0.2.47/../../x']) assert.equal(server.shellFeed(row, v), null, String(v));
  assert.equal(server.shellFeed({ ...row, releasesBase: 'http://varic.example/desktop' }, '0.2.47'), null, 'never a plain-http feed');
  const cloud = server.resolve({ baseDir: base(t), fallback: LANE });
  assert.equal(server.shellFeed(cloud, '0.2.47'), 'https://varic.example/desktop/shell-manifest.json', 'the default keeps its own feed');
});

test('MDM wins over everything and locks the server', (t) => {
  const dir = base(t);
  server.remember(dir, 'https://other.example', 'link');
  const row = server.resolve({ baseDir: dir, fallback: LANE, managed: ACME });
  assert.equal(row.origin, ACME);
  assert.deepEqual([row.locked, row.via], [true, 'mdm']);
});

test('a bad stored value is logged and skipped, never half-used', (t) => {
  const dir = base(t);
  store(dir, { origin: 'http://varic.acme.com' });
  const logs = [];
  const row = server.resolve({ baseDir: dir, fallback: LANE, log: (l) => logs.push(l) });
  assert.equal(row.origin, 'https://app.varic.example');
  assert.equal(row.locked, false);
  assert.equal(logs.length, 1);
  for (const junk of ['{not json', '[]', 'null', '"x"']) {
    fs.writeFileSync(path.join(dir, server.FILE), junk);
    assert.equal(server.resolve({ baseDir: dir, fallback: LANE }).origin, 'https://app.varic.example', junk);
  }
});

// An administrator's spelling is made canonical before it is checked.
test('MDM: a trailing slash, upper case or a default port is the same server, locked', (t) => {
  for (const spelling of ['https://varic.acme.com/', 'https://Varic.ACME.com', 'https://varic.acme.com:443', '  https://varic.acme.com  ']) {
    const row = server.resolve({ baseDir: base(t), fallback: LANE, managed: spelling });
    assert.deepEqual([row.origin, row.apiUrl, row.locked, row.via], [ACME, ACME, true, 'mdm'], spelling);
  }
  assert.equal(server.canonical('https://x:443'), 'https://x');
});

// Set but unusable: LOCKED, on no server, with a sentence — never quietly the default.
test('MDM: a value that is set but not a server is an error, locked, with no fallback', async (t) => {
  for (const garbage of ['garbage', 'http://varic.acme.com', 'https://varic.acme.com/login', 'https://10.0.0.5', 'https://a..com', 'https://u:p@acme.com']) {
    const dir = base(t);
    server.remember(dir, 'https://other.example', 'link');
    const logs = [];
    const row = server.resolve({ baseDir: dir, fallback: LANE, managed: garbage, log: (l) => logs.push(l) });
    assert.deepEqual([row.origin, row.apiUrl, row.locked, row.via, row.isDefault], [null, null, true, 'mdm', false], garbage);
    assert.equal(row.uiManifestUrl, null, 'no update feed');
    assert.match(row.error, /Your organisation set this app's server to .* not an https server address/);
    assert.equal(logs.length, 1);
    assert.deepEqual(server.describe(row), { origin: null, host: '', locked: true, error: row.error });
    const res = await server.switchTo('https://other.example', { baseDir: dir, server: row, dialog: null, win: null, relaunch: () => assert.fail('relaunched') });
    assert.match(res.error, /organisation manages/);
  }
  // Blank is "not set".
  assert.equal(server.resolve({ baseDir: base(t), fallback: LANE, managed: '   ' }).locked, false);
});

test('the window shows the MDM sentence where it would show the https refusal', () => {
  const src = fs.readFileSync(require.resolve('../lib/cloudview.js'), 'utf8');
  assert.match(src, /if \(!origin\) return void showSentence\(ctx\.serverError \|\| NOT_HTTPS\);/);
  assert.match(fs.readFileSync(require.resolve('../main.js'), 'utf8'), /serverError: SERVER\.error \|\| null/);
});

test('an MDM server is kept in the history, so it can be switched back to once the policy goes', (t) => {
  const dir = base(t);
  server.remember(dir, 'https://other.example', 'link');
  server.recordUsed(dir, ACME, new Date('2026-10-01T00:00:00Z'));
  server.recordUsed(dir, ACME);
  assert.equal(server.readStore(dir).origin, 'https://other.example', 'not chosen');
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  assert.deepEqual(server.list(dir, row).map((s) => s.origin), ['https://other.example', ACME, 'https://app.varic.example']);
  assert.match(fs.readFileSync(require.resolve('../main.js'), 'utf8'), /if \(SERVER\.via === 'mdm' && SERVER\.origin\) server\.recordUsed\(BASE_DIR, SERVER\.origin\);/);
});

// A server is named by its host, whichever lane built the app.
test('every server is named by its host: no row, list entry or page fact names a kind of server', (t) => {
  const row = server.resolve({ baseDir: base(t), fallback: LANE });
  for (const key of ['isCloud', 'cloudOrigin']) assert.ok(!(key in row), key);
  assert.ok(!('isCloud' in server.describe(row)));
  assert.equal(server.nameOf(row.origin, row), 'app.varic.example');
  assert.equal(server.CLOUD, undefined);
  assert.doesNotMatch(fs.readFileSync(require.resolve('../lib/server.js'), 'utf8'), /Varic Cloud/);
});

test('the server\'s apiUrl is its canonical origin, whatever the lane spelled', (t) => {
  const lane = { ...LANE, apiUrl: 'https://app.varic.example/' };
  const row = server.resolve({ baseDir: base(t), fallback: lane });
  assert.equal(row.apiUrl, 'https://app.varic.example');
  assert.equal(row.defaultOrigin, 'https://app.varic.example');
});

// No environment variable is a source. resolve takes none, and main.js hands it none.
test('no environment variable names the server', (t) => {
  const before = { ...process.env };
  Object.assign(process.env, { VARIC_URL: ACME, VARIC_SERVER: ACME, VARIC_API_URL: ACME });
  t.after(() => { for (const k of ['VARIC_URL', 'VARIC_SERVER', 'VARIC_API_URL']) if (!(k in before)) delete process.env[k]; });
  assert.equal(server.resolve({ baseDir: base(t), fallback: LANE }).origin, 'https://app.varic.example');
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.match(main, /server\.resolve\(\{ baseDir: BASE_DIR, fallback: LANE, managed: MANAGED, packaged: app\.isPackaged, log: console\.warn \}\)/);
});

// ── the servers a computer has used ─────────────────────────────────────────

test('the list: current first, the default always there and marked, hidden ones not, each once', (t) => {
  const dir = base(t);
  server.remember(dir, 'https://beta.example', 'link', new Date('2026-09-12T00:00:00Z'));
  server.remember(dir, ACME, 'link', new Date('2026-10-03T00:00:00Z'));
  const stored = server.readStore(dir);
  store(dir, { ...stored, servers: [...stored.servers, { origin: 'https://gone.example', at: 'x', hidden: true }, { origin: 'http://bad.example' }] });
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  assert.deepEqual(server.list(dir, row), [
    { origin: ACME, host: 'varic.acme.com', current: true, isDefault: false, at: '2026-10-03T00:00:00.000Z' },
    { origin: 'https://beta.example', host: 'beta.example', current: false, isDefault: false, at: '2026-09-12T00:00:00.000Z' },
    { origin: 'https://app.varic.example', host: 'app.varic.example', current: false, isDefault: true, at: null },
  ]);
});

// server.json is a file anyone with this user's rights can edit: what reaches the page is checked.
test('the list hands the page only checked fields; a malformed entry is dropped', (t) => {
  const dir = base(t);
  store(dir, {
    origin: ACME,
    servers: [
      { origin: ACME, at: '<img src=x onerror=alert(1)>', extra: { evil: true } },
      { origin: 'https://beta.example', at: 12345, hidden: 'yes' },
      { origin: 'https://gamma.example', at: '2026-10-01T00:00:00Z', hidden: true },
      null, 'https://string.example', 42, { origin: { toString: () => ACME } }, { at: 'no origin' },
    ],
  });
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  assert.deepEqual(server.list(dir, row), [
    { origin: ACME, host: 'varic.acme.com', current: true, isDefault: false, at: null },
    { origin: 'https://beta.example', host: 'beta.example', current: false, isDefault: false, at: null },
    { origin: 'https://app.varic.example', host: 'app.varic.example', current: false, isDefault: true, at: null },
  ]);
  // A remember rewrites the history clean.
  server.remember(dir, 'https://beta.example', 'switch', new Date('2026-10-05T00:00:00Z'));
  assert.deepEqual(server.readStore(dir).servers, [
    { origin: 'https://beta.example', at: '2026-10-05T00:00:00.000Z' },
    { origin: ACME, at: null },
    { origin: 'https://gamma.example', at: '2026-10-01T00:00:00.000Z', hidden: true },
  ]);
});

test('server.json holds the choice and the history, and is written whole', (t) => {
  const dir = base(t);
  server.remember(dir, ACME, 'link', new Date('2026-10-03T00:00:00Z'));
  server.remember(dir, 'https://app.varic.example', 'switch', new Date('2026-10-04T00:00:00Z'));
  server.remember(dir, ACME, 'switch', new Date('2026-10-05T00:00:00Z'));
  assert.deepEqual(server.readStore(dir), {
    origin: ACME, via: 'switch', at: '2026-10-05T00:00:00.000Z',
    servers: [{ origin: ACME, at: '2026-10-05T00:00:00.000Z' }, { origin: 'https://app.varic.example', at: '2026-10-04T00:00:00.000Z' }],
  });
  assert.deepEqual(fs.readdirSync(dir), [server.FILE], 'no temp file left behind');
  if (process.platform !== 'win32') assert.equal(fs.statSync(path.join(dir, server.FILE)).mode & 0o777, 0o600);
});

test('what the page is told: the origin and the facts, nothing else', (t) => {
  const row = server.resolve({ baseDir: base(t), fallback: LANE });
  assert.deepEqual(server.describe(row), { origin: 'https://app.varic.example', host: 'app.varic.example', locked: false });
});

// ── the switch ──────────────────────────────────────────────────────────────

function switching(t, { response = 1, managed = '' } = {}) {
  const dir = base(t);
  server.remember(dir, ACME, 'link');
  server.remember(dir, 'https://app.varic.example', 'switch');
  const asked = [];
  const relaunched = [];
  const deps = {
    baseDir: dir,
    server: server.resolve({ baseDir: dir, fallback: LANE, managed }),
    dialog: { showMessageBox: async (win, opts) => { asked.push([win, opts]); return { response }; } },
    win: { id: 'main' },
    relaunch: () => relaunched.push(true),
  };
  return { dir, asked, relaunched, deps };
}

test('a switch asks natively, Cancel the default, then writes the choice and relaunches', async (t) => {
  const { dir, asked, relaunched, deps } = switching(t);
  assert.deepEqual(await server.switchTo(ACME, deps), { ok: true });
  const [[win, opts]] = asked;
  assert.deepEqual(win, { id: 'main' });
  assert.deepEqual(opts.buttons, ['Cancel', 'Switch']);
  assert.equal(opts.defaultId, 0);
  assert.equal(opts.cancelId, 0);
  assert.equal(opts.message, 'Switch to varic.acme.com?');
  assert.ok(opts.detail.startsWith(`${ACME}\n`), 'the full origin, first');
  assert.match(opts.detail, /Your app\.varic\.example data stays on this computer/);
  assert.equal(relaunched.length, 1);
  assert.equal(server.readStore(dir).origin, ACME);
});

test('Cancel changes nothing', async (t) => {
  const { dir, relaunched, deps } = switching(t, { response: 0 });
  assert.deepEqual(await server.switchTo(ACME, deps), { ok: false, canceled: true });
  assert.equal(relaunched.length, 0);
  assert.equal(server.readStore(dir).origin, 'https://app.varic.example');
});

test('no switch to a server never used, an invalid one, or under MDM; none to the current one', async (t) => {
  const { asked, relaunched, deps } = switching(t);
  for (const origin of ['https://new.example', 'http://varic.acme.com', `${ACME}/`, '', undefined, null, 42, { origin: ACME }]) {
    const res = await server.switchTo(origin, deps);
    assert.equal(res.ok, false, String(origin));
    assert.match(res.error, /not a server this app has used/);
  }
  assert.deepEqual(await server.switchTo('https://app.varic.example', deps), { ok: true, current: true });
  const managed = switching(t, { managed: ACME });
  assert.match((await server.switchTo('https://app.varic.example', managed.deps)).error, /organisation manages/);
  assert.deepEqual([asked, relaunched, managed.asked, managed.relaunched], [[], [], [], []]);
});

// Three clicks while the dialog is open: one dialog, one relaunch; the first click gets the
// answer, the others are told a dialog is open — never handed the first one's answer.
test('switches run one at a time: a call while one is open is refused as busy', async (t) => {
  const { asked, relaunched, deps } = switching(t);
  let answer;
  deps.dialog.showMessageBox = (win, opts) => { asked.push(opts); return new Promise((r) => { answer = r; }); };
  let reads = 0;
  const run = server.switcher(() => { reads += 1; return deps; });
  const calls = [run(ACME), run(ACME), run('https://app.varic.example')];
  const busy = { ok: false, busy: true, error: 'Answer the open dialog first.' };
  assert.deepEqual(await calls[1], busy);
  assert.deepEqual(await calls[2], busy);
  answer({ response: 1 });
  assert.deepEqual(await calls[0], { ok: true });
  assert.deepEqual([asked.length, relaunched.length, reads], [1, 1, 1]);
  // Once it is answered, the next call is a new switch.
  deps.dialog.showMessageBox = async () => ({ response: 0 });
  assert.deepEqual(await run(ACME), { ok: false, canceled: true });
  assert.equal(reads, 2);
});

test('the switch channel answers the app\'s own page only, one switch at a time, and takes no args', () => {
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.match(main, /ipcMain\.handle\('switch-server', \(e, args\) => \(fromAppWindow\(e\) \? servers\.switchTo\(args && args\.origin\) : \{ ok: false, error: 'Not allowed\.' \}\)\);/);
  assert.match(main, /ipcMain\.handle\('choose-server', \(e\) => \(fromAppWindow\(e\) \? servers\.choose\(\) : \{ ok: false, error: 'Not allowed\.' \}\)\);/);
  assert.match(main, /const servers = serverchoose\.install\(/);
  assert.match(main, /const fromAppWindow = fromAppPage\(ctx\);/);
});

// ── the server's own version, for the chip ──────────────────────────────────

test('the version: the server\'s own, none when it names none, offline when it cannot be reached', async () => {
  const answer = (status, body) => async (url, opts) => {
    assert.equal(opts.redirect, 'error');
    return new Response(JSON.stringify(body), { status });
  };
  const none = { version: null, min_app_version: null, api_contract: null, shell_contract: null, runner_contract: null };
  const full = { version: '1.5.2', min_app_version: '1.4.0', api_contract: 7, shell_contract: 21, runner_contract: 3 };
  assert.deepEqual(await server.version('https://v1.example', answer(200, { ...full, extra: 'dropped' })), full);
  // Remembered whole for the launch: the chip mounts per page, and the version checks reuse it.
  assert.deepEqual(await server.version('https://v1.example', async () => { throw new Error('not asked'); }), full);
  assert.deepEqual(await server.version('https://v2.example', answer(404, null)), none);
  assert.deepEqual(await server.version('https://v3.example', answer(200, { version: '<script>' })), none);
  // Each field checked on its own: a malformed one is null, the rest stand.
  assert.deepEqual(
    await server.version('https://v7.example', answer(200, { version: '2.0.0', min_app_version: 'x y', api_contract: -1, shell_contract: '21', runner_contract: 1.5 })),
    { ...none, version: '2.0.0' },
  );
  assert.deepEqual(await server.version('https://v8.example', answer(200, [1, 2])), none);
  assert.deepEqual(await server.version('https://v4.example', answer(502, null)), { offline: true });
  assert.deepEqual(await server.version('https://v5.example', async () => { throw new Error('ECONNREFUSED'); }), { offline: true });
  const asked = [];
  await server.version('https://v6.example', async (url) => { asked.push(url); return new Response('{}'); });
  assert.deepEqual(asked, ['https://v6.example/api/version/']);
});

// A server that streams forever (or says it will send a lot) is cut off, never buffered whole.
test('the version: a body over 16 KB is not read, and one that never ends is cut off', async () => {
  const none = { version: null, min_app_version: null, api_contract: null, shell_contract: null, runner_contract: null };
  let pulled = 0;
  let cancelled = false;
  const endless = new ReadableStream({
    pull(c) { pulled += 1; c.enqueue(new Uint8Array(4096).fill(32)); },
    cancel() { cancelled = true; },
  });
  assert.deepEqual(await server.version('https://endless.example', async () => new Response(endless)), none);
  assert.ok(cancelled, 'the stream is cancelled');
  assert.ok(pulled * 4096 <= server.VERSION_MAX_BYTES + 3 * 4096, `read ${pulled} chunks`);
  const big = new Response('{}', { headers: { 'Content-Length': String(server.VERSION_MAX_BYTES + 1) } });
  assert.deepEqual(await server.version('https://big.example', async () => big), none);
  const padded = `{"version":"1.0.0"}${' '.repeat(server.VERSION_MAX_BYTES - 20)}`;
  assert.equal((await server.version('https://fits.example', async () => new Response(padded))).version, '1.0.0');
});

// On Windows and Linux a varic:// link arrives in argv; a relaunch must not fire it again on
// the server just switched to.
test('a relaunch drops any varic: link from the arguments and keeps the rest', () => {
  assert.deepEqual(
    server.relaunchArgs(['/Apps/Varic', '.', '--remote-debugging-port=9333', 'varic://open?project_id=3', 'VARIC://connect?server=x', '--flag']),
    ['.', '--remote-debugging-port=9333', '--flag'],
  );
  assert.deepEqual(server.relaunchArgs(['/Apps/Varic']), []);
  assert.deepEqual(server.relaunchArgs(['/Apps/Varic UAT', 'varic-uat://open?project_id=3', 'VARIC-UAT:connect?server=x', '--varic-x']), ['--varic-x']);
  assert.match(fs.readFileSync(require.resolve('../main.js'), 'utf8'), /app\.relaunch\(\{ args: server\.relaunchArgs\(process\.argv\) \}\)/);
});

// A policy that is there but cannot be read locks like a bad one, on the fixed no-server profile.
test('an unreadable managed setting is locked, on no server', (t) => {
  const { UNREADABLE } = require('../lib/server-mdm');
  const row = server.resolve({ baseDir: base(t), fallback: LANE, managed: UNREADABLE });
  assert.deepEqual([row.origin, row.locked, row.via], [null, true, 'mdm']);
  assert.match(row.error, /not an https server address/);
  const { serverDir, isServerDir } = require('../lib/devdata');
  assert.equal(serverDir('/x/varic-desktop-backend', row.origin), '/x/varic-desktop-backend-s-none');
  assert.equal(isServerDir('/x/varic-desktop-backend-s-none'), true);
});

test('Electron-free', () => {
  assert.doesNotMatch(fs.readFileSync(require.resolve('../lib/server.js'), 'utf8'), /require\('electron'\)/);
});

// ── Forget: hidden from the list, its data kept ─────────────────────────────

test('forget hides a server used before; choosing it again shows it again', (t) => {
  const dir = base(t);
  server.remember(dir, 'https://beta.example', 'link', new Date('2026-09-12T00:00:00Z'));
  server.remember(dir, ACME, 'link', new Date('2026-10-03T00:00:00Z'));
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  assert.deepEqual(server.forget(dir, row, 'https://beta.example'), { ok: true });
  assert.deepEqual(server.list(dir, row).map((s) => s.origin), [ACME, 'https://app.varic.example']);
  assert.equal(server.readStore(dir).origin, ACME, 'the choice is untouched');
  server.remember(dir, 'https://beta.example', 'switch');
  assert.ok(server.list(dir, server.resolve({ baseDir: dir, fallback: LANE })).some((s) => s.origin === 'https://beta.example'));
});

test('forget refuses the current, the default, an unknown server and any under MDM, and writes nothing', (t) => {
  const dir = base(t);
  server.remember(dir, 'https://beta.example', 'link');
  server.remember(dir, ACME, 'link');
  const before = fs.readFileSync(path.join(dir, server.FILE), 'utf8');
  const row = server.resolve({ baseDir: dir, fallback: LANE });
  const locked = server.resolve({ baseDir: dir, fallback: LANE, managed: ACME });
  assert.deepEqual(server.forget(dir, row, ACME), { ok: false, error: "You're using this server." });
  assert.deepEqual(server.forget(dir, row, 'https://app.varic.example'), { ok: false, error: 'This server is always listed.' });
  assert.deepEqual(server.forget(dir, row, 'https://never.example'), { ok: false, error: 'That is not a server this app has used.' });
  assert.deepEqual(server.forget(dir, row, 'javascript:alert(1)'), { ok: false, error: 'That is not a server this app has used.' });
  assert.deepEqual(server.forget(dir, locked, 'https://beta.example'), { ok: false, error: server.LOCKED });
  assert.equal(fs.readFileSync(path.join(dir, server.FILE), 'utf8'), before);
});

test('the version, fresh: asked again past what this launch remembered', async () => {
  let n = 0;
  const answer = async () => new Response(JSON.stringify({ version: `1.${(n += 1)}.0`, min_app_version: '1.0.0' }));
  assert.equal((await server.version('https://fresh.example', answer)).version, '1.1.0');
  assert.equal((await server.version('https://fresh.example', answer)).version, '1.1.0');
  assert.equal((await server.version('https://fresh.example', answer, { fresh: true })).version, '1.2.0');
  assert.equal((await server.version('https://fresh.example', answer)).version, '1.2.0');
});
