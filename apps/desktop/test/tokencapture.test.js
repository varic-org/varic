// Unit tests for lib/tokencapture (M7 Phase 5c) — the PURE scraping/parsing + the
// captureSetupToken state machine driven by an INJECTED fake spawn (the real OAuth
// round-trip can't run headless). NEVER asserts the token via logs.
const { test } = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const tc = require('../lib/tokencapture');

// A real captured fragment from the SPIKE (ANSI/TUI noise around the URL), with a
// fake token appended to simulate the post-authorize success line.
const ANSI_URL = '\x1B[?25l\x1B]0;\x07· Opening \x1B[1mbrowser\x1B[0m to sign in…\r\n' +
  'Visit: https://claude.com/cai/oauth/authorize?code=true&client_id=abc-123\r\n';
// The fixture token is REALISTIC LENGTH on purpose. It used to be 37 characters,
// and that is what let the wrap bug through review: parseToken sealed whatever the
// regex matched, the fixture was short enough to match whole, and a real 108-char
// token that the TUI wrapped at column 80 was stored as 79 characters — refused by
// the vendor with the same words it uses for an expired sign-in.
const ANSI_TOKEN = '\x1B[32m✓\x1B[0m Success! Token: sk-ant-oat01-DEADbeef_cafe-1234567890-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX\r\n';

// ── pure: stripAnsi / parseToken / parseAuthorizeUrl ──────────────────────────
test('stripAnsi removes CSI/OSC/control bytes', () => {
  const clean = tc.stripAnsi(ANSI_URL);
  assert.ok(!clean.includes('\x1B'));
  assert.ok(clean.includes('Opening browser to sign in'));
  assert.ok(clean.includes('https://claude.com/cai/oauth/authorize'));
});

test('parseAuthorizeUrl extracts the authorize URL from an ANSI stream', () => {
  assert.equal(
    tc.parseAuthorizeUrl(ANSI_URL),
    'https://claude.com/cai/oauth/authorize?code=true&client_id=abc-123');
});

// ── The wrap bug (2026-09-06) ───────────────────────────────────────────────
// `setup-token` renders into a TUI that wraps at the PTY width. At the default 80
// columns a 108-character token arrived as 79 characters plus a line break, and the
// regex — anchored on one line — sealed the fragment. Anthropic refuses it with
// "OAuth access token is invalid", which is ALSO its wording for a token that really
// expired, so every symptom pointed at the account: a freshly connected project said
// "your Claude sign-in expired" on its first message, and reconnecting captured
// another equally broken fragment. These pin both halves of the fix.
const REAL_LEN_TOKEN = ANSI_TOKEN.match(/sk-ant-oat[0-9A-Za-z_-]+/)[0];

test('parseToken heals the REAL setup-token stream shape', () => {
  // Captured from a live `claude setup-token` run on 2026-09-06 (v2.1.186) with the
  // VARIC_TOKEN_CAPTURE_DEBUG dump. The renderer does NOT print a newline: it emits
  // 79 characters, a carriage return, a CURSOR-DOWN escape, an indent space, then
  // the remaining 29. That is why the first fix — which split on \n — healed
  // nothing, and why the token was stored 29 characters short.
  const head = REAL_LEN_TOKEN.slice(0, 79);
  const tail = REAL_LEN_TOKEN.slice(79);
  const stream =
    ' Your OAuth token (valid for 1 year):\x1B[K\r\x1B[1B\x1B[K\r\x1B[1B ' +
    head + '\r\x1B[1B ' + tail + '\r\x1B[1C';
  assert.equal(tc.parseToken(stream), REAL_LEN_TOKEN);
});

// ── The SKIPPED-CELL bug (2026-09-06, the second half) ──────────────────────
// Fixing the wrap got the capture to 106 of 108 characters, and the last two were
// the real lesson: setup-token's painter is INCREMENTAL. Where the character
// already on screen equals the one being drawn, it does not redraw it — it jumps
// over the cell with a cursor escape. Those characters are NEVER SENT. No regex
// over the stream can recover them, however it is written, because they are not
// in the stream; the only way to read an incremental painter is to replay it.
//
// The captured run skipped exactly one cell per row, both times over a character
// left behind by the authorize-URL block painted moments earlier. That is what
// these pin — and note that every other fixture in this file would still pass
// against the old stream-scraping parser, which is why the bug survived them.
const SKIP_ROW0 = REAL_LEN_TOKEN[67];   // lands on column 69 of the first row
const SKIP_ROW1 = REAL_LEN_TOKEN[79];   // lands on column 2 of the second

// FRAME 1 — the authorize-URL block. Only two of its characters matter: the two
// that coincidentally equal the token characters about to be drawn over them.
const URL_FRAME =
  'u'.repeat(68) + SKIP_ROW0 + 'v'.repeat(11) + '\r\n' +
  'w' + SKIP_ROW1 + 'x'.repeat(28) + '\r\n';
// FRAME 2 — the success frame: cursor back up two rows, repaint the token, and
// jump over the two cells that already hold the right character.
const SUCCESS_FRAME =
  '\x1B[2A' +
  '\r ' + REAL_LEN_TOKEN.slice(0, 67) + '\x1B[70G' + REAL_LEN_TOKEN.slice(68, 79) +
  '\r\x1B[1B \x1B[3G' + REAL_LEN_TOKEN.slice(80);

test('renderScreen restores a cell the painter refused to redraw', () => {
  const rows = tc.renderScreen(URL_FRAME + SUCCESS_FRAME);
  // The row reads whole even though its 69th character was never transmitted.
  assert.equal(rows[0], ' ' + REAL_LEN_TOKEN.slice(0, 79));
  assert.equal(rows[1], ' ' + REAL_LEN_TOKEN.slice(79));
});

test('parseToken recovers a token whose cells the painter skipped', () => {
  // The exact shape of the 2026-09-06 capture: wrapped at 80 AND missing one cell
  // per row. The stream-scraping parser returned 106 of 108 characters here — a
  // token that seals, reads as connected, and fails every call afterwards.
  assert.equal(tc.parseToken(URL_FRAME + SUCCESS_FRAME), REAL_LEN_TOKEN);
});

test('parseToken reads a half-arrived buffer without crashing', () => {
  // parseToken runs on every chunk, so the buffer routinely ends mid-escape. It
  // must never throw, and must never return something too short to be a token.
  // It CANNOT promise the reading is right: mid-repaint the row still holds the
  // frame underneath, and the parser is not allowed to distrust stale cells (the
  // painter deliberately leaves some of the token in them). Believing a reading
  // only after the output settles is captureSetupToken's job, pinned below.
  const whole = URL_FRAME + SUCCESS_FRAME;
  for (let cut = 1; cut < whole.length; cut += 1) {
    const got = tc.parseToken(whole.slice(0, cut));
    assert.ok(got === null || got.length >= 100, `sealed a short fragment at byte ${cut}`);
  }
  assert.equal(tc.parseToken(whole), REAL_LEN_TOKEN);
});

test('parseAuthorizeUrl returns the WHOLE url the TUI painted across rows', () => {
  // ~350 characters over five full-width rows. Flattening the stream instead of
  // replaying it hands the user the first 80 characters — a link that cannot work.
  const url = 'https://claude.com/cai/oauth/authorize?code=true&client_id='
    + 'a'.repeat(40) + '&redirect_uri=https%3A%2F%2Fplatform.claude.com&scope=user%3Ainference'
    + '&code_challenge=' + 'b'.repeat(43) + '&state=' + 'c'.repeat(43);
  const painted = url.replace(/(.{80})/g, '$1\r\n') + '\r\n\r\n Paste code here if prompted >\r\n';
  assert.equal(tc.parseAuthorizeUrl(painted), url);
});

test('parseToken heals a token the TUI wrapped at 80 columns', () => {
  const wrapped = REAL_LEN_TOKEN.replace(/(.{79})/g, '$1\n');
  assert.equal(tc.parseToken('Paste this token:\n' + wrapped + '\ndone'), REAL_LEN_TOKEN);
});

test('parseToken heals a token wrapped more than once', () => {
  const wrapped = REAL_LEN_TOKEN.replace(/(.{64})/g, '$1\n');
  assert.equal(tc.parseToken(wrapped + '\ntrailer'), REAL_LEN_TOKEN);
});

test('parseToken does NOT glue the next word onto an unwrapped token', () => {
  // The healing must not fire when the line ended on purpose — otherwise the token
  // grows by whatever word follows it, which is just as unusable as a fragment.
  assert.equal(tc.parseToken('Here it is: ' + REAL_LEN_TOKEN + '\nthanks'), REAL_LEN_TOKEN);
});

test('parseToken REFUSES a fragment rather than sealing it', () => {
  // The whole point: a stored fragment reads as connected and fails on every call
  // afterwards with the vendor's phrase for an expired sign-in. One honest failure
  // at capture time is worth a week of "reconnect does nothing".
  assert.equal(tc.parseToken('sk-ant-oat01-' + 'A'.repeat(66)), null);
});

test('parseToken extracts sk-ant-oat… from an ANSI/TUI stream', () => {
  assert.equal(tc.parseToken(ANSI_TOKEN), 'sk-ant-oat01-DEADbeef_cafe-1234567890-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX');
});

test('parseToken returns null when no token present (URL-only / error output)', () => {
  assert.equal(tc.parseToken(ANSI_URL), null);
  assert.equal(tc.parseToken('Error: not logged in / no subscription'), null);
  assert.equal(tc.parseToken(''), null);
});

test('parseToken does not mistake an api key (sk-ant-…) for a token', () => {
  assert.equal(tc.parseToken('sk-ant-api03-NOTATOKEN'), null);
});

// ── scriptArgs: one branch per platform, all of them ASSERTED ON EVERY HOST ────
//
// This used to `if (os.platform() === ...)` its way to whichever branch the host
// happened to be, so darwin's contract was never checked on CI and linux's went
// stale unnoticed until preflight widened. scriptArgs now takes the platform, so
// all four branches are pinned from any machine.
test('scriptArgs builds a BSD script(1) PTY invocation on darwin', () => {
  assert.deepEqual(tc.scriptArgs('/bundle/claude', 'darwin'), {
    command: 'script', args: ['-q', '/dev/null', '/bundle/claude', 'setup-token'],
  });
});

test('scriptArgs builds a util-linux script(1) invocation on linux, path quoted', () => {
  // Single-quoted on purpose: util-linux `-c` runs the string through a shell, so an
  // unquoted path splits on the first space in the install dir.
  assert.deepEqual(tc.scriptArgs('/bundle/claude', 'linux'), {
    command: 'script', args: ['-qec', "'/bundle/claude' setup-token", '/dev/null'],
  });
});

test('scriptArgs runs setup-token DIRECTLY on win32 and marks the run PTY-less', () => {
  // Windows has no script(1) and no PTY without a native module. It used to answer
  // null here, which sent every Windows user straight to the paste box without the
  // capture ever being attempted. Now it attempts it, and `noPty` is what arms the
  // first-output deadline that decides whether the attempt was worth anything.
  assert.deepEqual(tc.scriptArgs('C:/bundle/claude.exe', 'win32'), {
    command: 'C:/bundle/claude.exe', args: ['setup-token'], noPty: true,
  });
});

test('scriptArgs still answers null on a platform we have no story for', () => {
  assert.equal(tc.scriptArgs('/bundle/claude', 'aix'), null);
});

test('scriptArgs defaults to the host platform when none is named', () => {
  const os = require('os');
  assert.deepEqual(tc.scriptArgs('/bundle/claude'), tc.scriptArgs('/bundle/claude', os.platform()));
});

// ── captureSetupToken: injected fake spawn drives the state machine ───────────
function fakeChild() {
  const c = new EventEmitter();
  c.stdout = new EventEmitter();
  c.stderr = new EventEmitter();
  c.kill = () => { c.killed = true; };
  return c;
}

test('captureSetupToken resolves the token when it appears in the stream', async () => {
  const child = fakeChild();
  const p = tc.captureSetupToken({ claudeCmd: 'claude', spawnFn: () => child, env: {} });
  // emit the URL first (no token), then the token line.
  child.stdout.emit('data', Buffer.from(ANSI_URL));
  child.stdout.emit('data', Buffer.from(ANSI_TOKEN));
  const res = await p;
  assert.equal(res.ok, true);
  assert.equal(res.token, 'sk-ant-oat01-DEADbeef_cafe-1234567890-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX');
  assert.ok(child.killed, 'child should be killed once the token is captured');
  // The sanitized result must not leak the token via any non-token field.
  assert.equal(res.reason, undefined);
});

test('captureSetupToken waits out a half-painted frame instead of sealing it', async () => {
  // The chunk boundary that broke this: the repaint has drawn ten characters of
  // the token, and the rest of the row is still the frame underneath. Read then,
  // the screen yields a full-LENGTH token made of the wrong CHARACTERS — which
  // seals, reads as connected, and fails every call afterwards. The capture must
  // take its answer from the settled screen, not the first long-enough reading.
  const whole = URL_FRAME + SUCCESS_FRAME;
  // ten token characters drawn, the rest of the row still the frame underneath
  const midPaint = URL_FRAME.length + '\x1B[2A\r '.length + 10;
  assert.notEqual(tc.parseToken(whole.slice(0, midPaint)), REAL_LEN_TOKEN,
    'fixture no longer reproduces the half-painted read');
  assert.ok(tc.parseToken(whole.slice(0, midPaint)),
    'fixture must still produce a plausible-looking wrong token at the cut');

  const child = fakeChild();
  const p = tc.captureSetupToken({ spawnFn: () => child, env: {} });
  child.stdout.emit('data', Buffer.from(whole.slice(0, midPaint)));
  child.stdout.emit('data', Buffer.from(whole.slice(midPaint)));
  const res = await p;
  assert.equal(res.ok, true);
  assert.equal(res.token, REAL_LEN_TOKEN);
});

test('captureSetupToken returns no_token when the process exits without a token', async () => {
  const child = fakeChild();
  const p = tc.captureSetupToken({ spawnFn: () => child, env: {} });
  child.stderr.emit('data', Buffer.from('Error: no subscription found'));
  child.emit('exit', 1, null);
  const res = await p;
  assert.equal(res.ok, false);
  assert.equal(res.code, 'no_token');
  assert.match(res.reason, /no token/i);
});

test('captureSetupToken surfaces a spawn error cleanly', async () => {
  const child = fakeChild();
  const p = tc.captureSetupToken({ spawnFn: () => child, env: {} });
  child.emit('error', new Error('ENOENT script'));
  const res = await p;
  assert.equal(res.ok, false);
  assert.equal(res.code, 'spawn_error');
  assert.match(res.reason, /could not start/i);
});

test('captureSetupToken times out if no token ever arrives', async () => {
  const child = fakeChild();
  const res = await tc.captureSetupToken({ spawnFn: () => child, env: {}, timeoutMs: 20 });
  assert.equal(res.ok, false);
  assert.equal(res.code, 'timeout');
  assert.ok(child.killed);
});

test('captureSetupToken honors an AbortSignal (cancel)', async () => {
  const child = fakeChild();
  const ac = new AbortController();
  const p = tc.captureSetupToken({ spawnFn: () => child, env: {}, signal: ac.signal });
  ac.abort();
  const res = await p;
  assert.equal(res.ok, false);
  assert.equal(res.code, 'canceled');
  assert.ok(child.killed);
});

test('captureSetupToken returns unsupported when no PTY mechanism (windows)', async () => {
  // Exercise the unsupported branch by stubbing scriptArgs → null on the module.
  const mod = require('../lib/tokencapture');
  const orig = mod.scriptArgs;
  mod.scriptArgs = () => null;
  let spawned = false;
  try {
    const res = await mod.captureSetupToken({ spawnFn: () => { spawned = true; return fakeChild(); }, env: {} });
    assert.equal(res.ok, false);
    assert.equal(res.code, 'unsupported');
    assert.equal(spawned, false, 'must not spawn when unsupported');
  } finally {
    mod.scriptArgs = orig;
  }
});

// ── Windows: the no-PTY attempt, and how it gives up ─────────────────────────
//
// Windows cannot hand setup-token a terminal without a native module, so the run is
// a plain pipe and the CLI either talks to it or waits forever for a tty. Nothing in
// this file can know which in advance, so the capture ASKS: it spawns, and treats the
// absence of a first byte as the answer. These pin both outcomes.
test('win32: a CLI that talks to the pipe yields a token — one-click works', async () => {
  const mod = require('../lib/tokencapture');
  const orig = mod.scriptArgs;
  mod.scriptArgs = (cmd) => ({ command: cmd, args: ['setup-token'], noPty: true });
  try {
    const child = fakeChild();
    const p = mod.captureSetupToken({ spawnFn: () => child, env: {}, firstOutputMs: 10000 });
    child.stdout.emit('data', Buffer.from(ANSI_URL));
    child.stdout.emit('data', Buffer.from(ANSI_TOKEN));
    const res = await p;
    assert.equal(res.ok, true);
    assert.ok(res.token.startsWith('sk-ant-oat'));
  } finally { mod.scriptArgs = orig; }
});

test('win32: total silence gives up as `unsupported` instead of hanging', async () => {
  // The whole point. Without the deadline this run burns the full five-minute
  // authorize window behind a spinner and then reports a timeout — which reads as
  // "you were too slow" rather than "this OS needs the paste box".
  const mod = require('../lib/tokencapture');
  const orig = mod.scriptArgs;
  mod.scriptArgs = (cmd) => ({ command: cmd, args: ['setup-token'], noPty: true });
  try {
    const child = fakeChild();
    const res = await mod.captureSetupToken({
      spawnFn: () => child, env: {}, firstOutputMs: 15, timeoutMs: 60000,
    });
    assert.equal(res.ok, false);
    assert.equal(res.code, 'unsupported');       // what Row.tsx keys on for the paste box
    assert.match(res.reason, /terminal/i);
    assert.ok(child.killed, 'the stuck child must not be left running');
  } finally { mod.scriptArgs = orig; }
});

test('win32: ANY output disarms the deadline — even an error the CLI prints', async () => {
  // A live pipe is a live pipe. Once bytes arrive, the existing exit/no_token paths
  // describe what went wrong far better than a blanket "this OS is unsupported".
  const mod = require('../lib/tokencapture');
  const orig = mod.scriptArgs;
  mod.scriptArgs = (cmd) => ({ command: cmd, args: ['setup-token'], noPty: true });
  try {
    const child = fakeChild();
    const p = mod.captureSetupToken({
      spawnFn: () => child, env: {}, firstOutputMs: 15, timeoutMs: 60000,
    });
    child.stderr.emit('data', Buffer.from('Error: not logged in\n'));
    await new Promise((r) => setTimeout(r, 40));   // outlive the deadline
    child.emit('exit', 1);
    const res = await p;
    assert.equal(res.code, 'no_token');            // NOT 'unsupported'
  } finally { mod.scriptArgs = orig; }
});

test('the deadline does not arm on a PTY platform', async () => {
  // darwin/linux go through script(1); a slow-to-paint run there must not be
  // mistaken for an unsupported OS.
  const mod = require('../lib/tokencapture');
  const orig = mod.scriptArgs;
  mod.scriptArgs = (cmd) => ({ command: 'script', args: ['-q', '/dev/null', cmd, 'setup-token'] });
  try {
    const child = fakeChild();
    const p = mod.captureSetupToken({
      spawnFn: () => child, env: {}, firstOutputMs: 10, timeoutMs: 60000,
    });
    await new Promise((r) => setTimeout(r, 40));   // well past the deadline
    child.stdout.emit('data', Buffer.from(ANSI_TOKEN));
    const res = await p;
    assert.equal(res.ok, true);
  } finally { mod.scriptArgs = orig; }
});

// ── commandExists on Windows: PATH lookup appends PATHEXT ────────────────────
test('commandExists finds a bare name via PATHEXT on Windows', function (t) {
  // `claude` is on disk as `claude.exe`. Joining the bare name found nothing, so the
  // capture reported `missing_cli` — "install it with npm i -g …" — about a CLI that
  // was installed and on PATH the whole time.
  if (process.platform !== 'win32') return t.skip('win32-only PATH semantics');
  const fs = require('fs');
  const os = require('os');
  const path = require('path');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-pathext-'));
  fs.writeFileSync(path.join(dir, 'faux-cli.exe'), 'MZ');
  const env = { PATH: dir, PATHEXT: '.COM;.EXE;.BAT;.CMD' };
  assert.equal(tc.commandExists('faux-cli', env), true);
  assert.equal(tc.commandExists('faux-cli.exe', env), true, 'an already-qualified name still resolves');
  assert.equal(tc.commandExists('not-there', env), false);
});

test('commandExists accepts an absolute path unchanged', () => {
  const fs = require('fs');
  const os = require('os');
  const path = require('path');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-abs-'));
  const exe = path.join(dir, process.platform === 'win32' ? 'cli.exe' : 'cli');
  fs.writeFileSync(exe, '#!/bin/sh\n', { mode: 0o755 });
  assert.equal(tc.commandExists(exe, {}), true);
  assert.equal(tc.commandExists(path.join(dir, 'nope.exe'), {}), false);
});
