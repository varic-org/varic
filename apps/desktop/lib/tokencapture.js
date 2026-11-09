// Capture a Claude subscription token by driving the bundled `claude setup-token`
// (M7 Phase 5c). setup-token is INTERACTIVE: with non-TTY stdin it hangs producing
// zero output, so it needs a pseudo-terminal. To avoid a native module (node-pty —
// the app has ZERO native deps today, and node-pty would force electron-rebuild +
// per-platform prebuilds + OTA-signing churn), we allocate a PTY for the child via
// the system `script` utility, which is present on macOS and Linux:
//   macOS/BSD:  script -q /dev/null  <cmd> <args...>
//   Linux/util: script -qec "<cmd ...>" /dev/null
// stdin is /dev/null ('ignore') so `script` doesn't tcgetattr a socketpair. The
// child then prints the authorize URL and, after the user authorizes in the
// browser, the token (sk-ant-oat...).
//
// WINDOWS has no `script`, and the only real PTY there is ConPTY, which is reachable
// only through a native module — the exact dependency this file was written to avoid.
// It used to answer `unsupported` on sight and send the user to the manual paste box.
// It now ATTEMPTS the capture with a plain pipe and lets the attempt answer the
// question: setup-token either writes its flow to a pipe (in which case renderScreen
// reads flat text as happily as a painted screen and one-click works) or waits for a
// terminal that will never arrive. The two are told apart by the first-output
// deadline below, so the paste fallback is reached in seconds when it is needed and
// not reached at all when it isn't. 5b's manual path stays the cross-platform floor.
//
// The pure renderScreen/parse* helpers are exported for unit testing. NEVER log the
// captured token.
const os = require('os');
const fs = require('fs');
const path = require('path');

// Strip OSC (\x1B]…BEL / ST), CSI/escape sequences, and lone control chars. Kept
// for callers that want flat text; the token/URL parsers do NOT use it — see
// renderScreen for why stripping escapes is not enough.
function stripAnsi(s) {
  return String(s)
    .replace(/\x1B\][^\x07\x1B]*(?:\x07|\x1B\\)/g, '')          // OSC ... BEL/ST
    .replace(/\x1B[@-Z\\-_]|\x1B\[[0-?]*[ -/]*[@-~]/g, '')      // CSI / 2-char escapes
    .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F]/g, '');              // stray control bytes
}

// ── WHY THIS FILE EMULATES A TERMINAL ────────────────────────────────────────
// `setup-token` does not PRINT its token — it PAINTS it, into a TUI, and the
// painter is INCREMENTAL: it re-draws only the cells that differ from what is
// already on screen, jumping over the rest with cursor-position escapes. Two
// consequences, and the second one cost a day:
//
//   1. The token wraps at the PTY width with no newline anywhere near it — the
//      renderer emits a carriage return and a cursor-down escape instead. A regex
//      anchored on one line captured 79 of 108 characters.
//   2. SOME OF THE TOKEN IS NEVER TRANSMITTED AT ALL. Where the character already
//      on screen happens to equal the character being drawn, the renderer skips
//      the cell. Observed on a real run: the token row arrived as 67 characters,
//      `\x1B[70G`, then 11 more — the character at column 69 was left over from
//      the authorize-URL block painted earlier, and coincidentally already
//      correct. It is the same optimisation that makes the renderer emit
//      "Store\x1B[8Gthis" rather than writing the space between the words.
//
// (2) is why healing the stream cannot work, however clever the regex: the bytes
// are not in the stream. The only correct reading of an incremental painter is to
// replay it — apply the cursor moves to a grid of cells and read the grid back.
// That also makes (1) fall out for free, because a wrapped token is simply two
// adjacent full-width rows.
//
// Anthropic rejects a fragment with `OAuth access token is invalid`, which is ALSO
// its wording for a token that genuinely expired — so every symptom pointed at the
// user's account rather than at this function. Hence the length floor below: a
// capture that cannot be read whole must FAIL, never seal what it managed to get.
const MIN_TOKEN_LEN = 100;
// Best-effort only, and it did NOT take effect on the observed macOS run: `script`
// sizes the PTY from an ioctl on its own stdin, which is /dev/null here, so the
// child rendered at the 80-column default regardless. Left in because a renderer
// that reads the environment instead is strictly better off with it, and because
// nothing downstream depends on it — renderScreen handles any width.
const CAPTURE_COLS = '1000';
// Guards the wrap-join in the rare screen where nothing is wider than this: below
// it, "this row reached the edge" is not evidence of anything.
const WRAP_MIN_COLS = 60;
// How long the output must stay unchanged before a captured token is believed.
// Frames arrive back-to-back in single writes, so this costs nothing on a flow that
// already waited for a browser round-trip.
const SETTLE_MS = 300;
// How long a PTY-less run (Windows) may stay COMPLETELY silent before we conclude the
// CLI is waiting on a terminal it will not get. It is not a timeout on the flow — the
// user still gets `timeoutMs` to authorize — only on the CLI's FIRST byte, which it
// emits as soon as it starts painting, long before anyone has opened a browser. 20s
// is generous on purpose: the bundled claude is a ~225 MB single-file binary and a
// cold start off a slow disk is the one innocent reason this could be slow.
const FIRST_OUTPUT_MS = 20 * 1000;
const _TOKEN_RE = /sk-ant-oat[0-9A-Za-z_-]{8,}/;

// Sent to the renderer as `reason` under code 'unsupported', which is what
// ProviderConnections/Row.tsx keys on to hide one-click and show the paste box.
const UNSUPPORTED_OS = 'One-click generate is unavailable on this OS — run `claude setup-token` in a terminal and paste the token.';
const UNSUPPORTED_NO_PTY = 'One-click generate could not drive `claude setup-token` here — it needs a real terminal on Windows. Run `claude setup-token` in PowerShell or Windows Terminal and paste the token below.';

// A trailing escape sequence cut in half by a chunk boundary. parseToken runs on
// every chunk, so the buffer routinely ends mid-sequence; rendering the fragment
// as text would drop stray '[' and digits into a cell.
const _PARTIAL_ESC_RE = /\x1B(?:\[[0-?]*[ -/]*|\][^\x07\x1B]*)?$/;

/**
 * Replay a terminal stream onto a grid and return its rows as strings.
 *
 * Deliberately minimal — it implements only what a line-oriented TUI painter
 * emits: CR, LF, BS, cursor up/down/forward/back (A/B/C/D), absolute column (G),
 * absolute position (H/f), and the erase-line / erase-display forms (K/J). Every
 * other escape is consumed and ignored, which is right for SGR colour and for the
 * mode-setting chatter (`\x1B[?25l`, `\x1B[?2004h`) that surrounds it.
 *
 * The grid GROWS rather than scrolling. Nothing here uses absolute row addressing
 * (the painter moves relatively — `\x1B[10A` then repaint downward), so unbounded
 * rows and a scrolling viewport give the same answer, and growing cannot lose the
 * earlier paint that the incremental painter is diffing against.
 */
function renderScreen(streamText) {
  const s = String(streamText).replace(_PARTIAL_ESC_RE, '');
  const rows = [];
  let r = 0;
  let c = 0;
  const rowAt = (i) => {
    while (rows.length <= i) rows.push([]);
    return rows[i];
  };
  const write = (ch) => {
    const row = rowAt(r);
    while (row.length < c) row.push(' ');   // cursor jumped past the end: pad
    row[c] = ch;
    c += 1;
  };

  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (ch === '\x1B') {
      const rest = s.slice(i);
      const osc = /^\x1B\][^\x07\x1B]*(?:\x07|\x1B\\)/.exec(rest);
      if (osc) { i += osc[0].length; continue; }
      const csi = /^\x1B\[([0-9;?<>]*)([ -/]*)([@-~])/.exec(rest);
      if (csi) {
        const raw = parseInt(csi[1], 10);
        const n = Number.isNaN(raw) ? 1 : raw;      // omitted parameter means 1…
        const mode = Number.isNaN(raw) ? 0 : raw;   // …except for K/J, where it means 0
        switch (csi[3]) {
          case 'A': r = Math.max(0, r - n); break;
          case 'B': r += n; break;
          case 'C': c += n; break;
          case 'D': c = Math.max(0, c - n); break;
          case 'G': c = Math.max(0, n - 1); break;
          case 'H': case 'f': {
            const p = csi[1].split(';');
            r = Math.max(0, (parseInt(p[0], 10) || 1) - 1);
            c = Math.max(0, (parseInt(p[1], 10) || 1) - 1);
            break;
          }
          case 'K': {
            const row = rowAt(r);
            if (mode === 0) row.length = Math.min(row.length, c);
            else if (mode === 1) { for (let k = 0; k < c && k < row.length; k += 1) row[k] = ' '; }
            else row.length = 0;
            break;
          }
          case 'J': {
            if (mode === 2 || mode === 3) { rows.length = 0; r = 0; c = 0; }
            else if (mode === 0) { rowAt(r).length = Math.min(rowAt(r).length, c); rows.length = r + 1; }
            break;
          }
          default: break;  // SGR, mode set/reset, device queries — no cursor effect
        }
        i += csi[0].length;
        continue;
      }
      const twoChar = /^\x1B[@-Z\\-_]/.exec(rest);
      i += twoChar ? twoChar[0].length : 1;
      continue;
    }
    if (ch === '\r') { c = 0; i += 1; continue; }
    // LF also returns to column 0. Strictly a line feed only moves DOWN, but the
    // PTY's ONLCR translation means a real stream never carries a bare LF (all 50
    // in the captured run were preceded by CR), so this changes nothing there —
    // and it lets plain text, which has no CRs at all, render as the lines it looks
    // like rather than a descending staircase.
    if (ch === '\n') { r += 1; c = 0; i += 1; continue; }
    if (ch === '\b') { c = Math.max(0, c - 1); i += 1; continue; }
    if (ch < ' ' || ch === '\x7F') { i += 1; continue; }
    write(ch);
    i += 1;
  }
  return rows.map((row) => row.join('').replace(/\s+$/, ''));
}

// Rejoin rows the terminal wrapped, so a value split across two lines reads as one.
// A row that reached the screen's own width ran out of room rather than ending on
// purpose — that is the only signal there is, and it is why the width is measured
// from the widest row rather than assumed to be 80. The continuation's indent (the
// TUI pads each line) is dropped, since it is layout and not content.
function _joinWrapped(rows) {
  const width = rows.reduce((m, row) => Math.max(m, row.length), 0);
  if (width < WRAP_MIN_COLS) return rows.join('\n');
  const out = rows.slice();
  let joined = '';
  for (let i = 0; i < out.length; i += 1) {
    const wraps = out[i].length >= width && i + 1 < out.length;
    joined += wraps ? out[i] : out[i] + '\n';
    if (wraps) out[i + 1] = out[i + 1].replace(/^[ \t]+/, '');
  }
  return joined;
}

// Extract the sk-ant-oat… subscription token from the painted screen, or null.
function parseToken(streamText) {
  const rows = renderScreen(streamText);
  // FIRST the ordinary case: the whole token on one row. If it is already a
  // plausible length nothing needs joining — and nothing may be glued to it, which
  // is the failure mode of joining unconditionally.
  const direct = rows.join('\n').match(_TOKEN_RE);
  if (direct && direct[0].length >= MIN_TOKEN_LEN) return direct[0];

  const healed = _joinWrapped(rows).match(_TOKEN_RE);
  // A FRAGMENT IS WORSE THAN NOTHING: it seals, the project reads as connected, and
  // every call afterwards fails with the vendor's phrase for an expired sign-in — so
  // the symptom points at the account instead of at the capture. One honest failure
  // at capture time is worth a week of "reconnect does nothing".
  return healed && healed[0].length >= MIN_TOKEN_LEN ? healed[0] : null;
}

// Extract the authorize URL (to show the user / for the guided state). Optional.
//
// Read off the wrap-joined screen for the same reason the token is: the URL is ~350
// characters and the TUI paints it across five full-width rows, so flattening the
// stream hands the user the first 80 characters of a link that cannot work.
//
// It reads the CURRENT screen, so call it while the user is still authorizing —
// which is the only moment the answer is wanted. Once setup-token paints its
// success frame it moves the cursor up and draws the token over the URL block, and
// from then on this correctly returns null: the URL is no longer on screen, and a
// spent authorize link is not worth showing anyone.
function parseAuthorizeUrl(streamText) {
  const m = _joinWrapped(renderScreen(streamText)).match(/https?:\/\/[^\s'"]+/);
  return m ? m[0] : null;
}

// Build the argv that runs `claudeCmd setup-token`, under a PTY via `script` where
// one exists. Returns { command, args, noPty? } or null on a platform we have no
// story for at all. `noPty: true` marks a run with no terminal behind it, which arms
// the first-output deadline in captureSetupToken.
//
// `platform` is a parameter rather than a straight os.platform() read so the unit
// tests can assert all three branches from one machine — the darwin and linux
// branches previously went stale precisely because only the host's own branch ever
// ran (see the note in test/tokencapture.test.js).
function scriptArgs(claudeCmd, platform = os.platform()) {
  if (platform === 'darwin') {
    // BSD script: `script -q /dev/null cmd arg…` (each token is its own argv entry).
    return { command: 'script', args: ['-q', '/dev/null', claudeCmd, 'setup-token'] };
  }
  if (platform === 'linux') {
    // util-linux script: `-q` quiet, `-e` return child exit code, `-c "cmd"` command.
    // `-c` runs the string via the shell, so single-quote the (app-controlled) path
    // — otherwise a space in the install dir splits the command. claudeCmd has no
    // untrusted input, but quoting keeps a spaced path robust.
    const quoted = `'${claudeCmd.replace(/'/g, `'\\''`)}'`;
    return { command: 'script', args: ['-qec', `${quoted} setup-token`, '/dev/null'] };
  }
  if (platform === 'win32') {
    // No `script`, and no PTY without a native module. Run it directly: spawn takes
    // the binary's absolute path (hostenv.claudeCmd already resolves the `.exe`), so
    // there is no shell here to quote a spaced install path for.
    return { command: claudeCmd, args: ['setup-token'], noPty: true };
  }
  return null; // unknown platform → caller falls back to manual paste.
}

function commandExists(cmd, env = process.env) {
  const value = String(cmd || '').trim();
  if (!value) return false;
  if (value.includes('/') || value.includes('\\')) {
    try {
      fs.accessSync(value, fs.constants.X_OK);
      return true;
    } catch {
      return false;
    }
  }
  const search = String(env.PATH || process.env.PATH || '').split(path.delimiter).filter(Boolean);
  // A bare name on Windows is not a filename — PATH lookup there appends one of
  // PATHEXT. `claude` is on disk as `claude.exe` (or `claude.cmd` for an npm shim),
  // so joining the bare name found nothing and this reported `missing_cli` about a
  // CLI that was installed and on PATH the whole time. Falls back to the usual list
  // when PATHEXT is unset, and stays a single empty suffix off Windows.
  // The trailing '' is for a name that ALREADY carries its extension (`claude.exe`):
  // without it every candidate becomes `claude.exe.EXE` and the lookup misses again,
  // one layer further in.
  const exts = process.platform === 'win32'
    ? String(env.PATHEXT || process.env.PATHEXT || '.EXE;.CMD;.BAT;.COM')
      .split(';').filter(Boolean).map((e) => (e.startsWith('.') ? e : '.' + e)).concat([''])
    : [''];
  for (const dir of search) {
    for (const ext of exts) {
      try {
        fs.accessSync(path.join(dir, value + ext), fs.constants.X_OK);
        return true;
      } catch {
        // keep searching
      }
    }
  }
  return false;
}

// Drive setup-token to completion and resolve the captured token. `spawnFn` is
// injectable for tests (defaults to child_process.spawn). Resolves:
//   { ok: true, token }                         — token captured
//   { ok: false, code, reason }                 — failed (no token / cli error / timeout / cancel / unsupported)
// NEVER includes the token in `reason` or logs.
function captureSetupToken({
  claudeCmd = 'claude',
  spawnFn,
  env,
  timeoutMs = 5 * 60 * 1000,   // the user may take minutes to authorize
  firstOutputMs = FIRST_OUTPUT_MS,  // only arms on a no-PTY (Windows) run
  signal,                       // optional AbortSignal for cancel
} = {}) {
  const spawn = spawnFn || require('child_process').spawn;
  if (!spawnFn && !commandExists(claudeCmd, env || process.env)) {
    return Promise.resolve({
      ok: false,
      code: 'missing_cli',
      reason: 'Claude Code CLI is not installed or not on PATH. Install it with `npm install -g @anthropic-ai/claude-code`, then relaunch varic from the terminal.',
    });
  }
  // Via module.exports so tests can monkeypatch scriptArgs (e.g. the windows path).
  const sa = module.exports.scriptArgs(claudeCmd);
  if (!sa) {
    return Promise.resolve({
      ok: false, code: 'unsupported', reason: UNSUPPORTED_OS,
    });
  }

  return new Promise((resolve) => {
    let raw = '';
    let settled = false;
    const child = spawn(sa.command, sa.args, {
      stdio: ['ignore', 'pipe', 'pipe'],
      // COLUMNS is the fix for the wrap, not a tidy-up: `script` sizes the PTY from
      // it, the TUI renders to that width, and at the default 80 a 108-character
      // token arrived as 79 characters and a line break. LINES is set alongside so
      // the renderer never decides to paginate instead.
      env: { ...(env || process.env), COLUMNS: CAPTURE_COLS, LINES: '200' },
    });

    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      clearTimeout(settle);
      clearTimeout(firstOut);
      if (signal) signal.removeEventListener('abort', onAbort);
      try { child.kill('SIGTERM'); } catch { /* already gone */ }
      resolve(result);
    };

    // A HALF-PAINTED SCREEN CAN LOOK COMPLETE. parseToken runs on every chunk, and
    // mid-repaint the token's row still holds characters from the frame underneath
    // it — glue them onto the token prefix and you get a plausible LENGTH made of
    // the wrong CHARACTERS, which is the one outcome worse than capturing nothing.
    //
    // No amount of parsing can rule this out, because the stale cells are sometimes
    // load-bearing: the painter SKIPS a cell whose existing character already
    // matches, so the parser cannot simply distrust what the previous frame left
    // (see renderScreen). The only sound answer is to let the screen settle — take
    // the last reading after the output stops changing, not the first one that
    // happens to be long enough.
    let pending = null;
    let settle = null;
    const onData = (d) => {
      raw += d.toString();
      const token = parseToken(raw);
      if (!token) return;
      pending = token;                       // a later chunk may correct this
      clearTimeout(settle);
      settle = setTimeout(() => finish({ ok: true, token: pending }), SETTLE_MS);
    };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);

    // NO PTY (Windows): is this CLI willing to talk to a pipe at all? The honest
    // signal is its FIRST byte. setup-token paints its opening frame immediately —
    // before the browser, before the user does anything — so silence here does not
    // mean "the user is slow", it means the CLI is blocked on a terminal that is
    // never coming. Answering `unsupported` at that moment costs the user 20
    // seconds and lands them on the paste box; not answering costs them the full
    // five-minute authorize window behind a spinner with no way out.
    //
    // `raw` and not a byte counter: any output at all — even the CLI's own error —
    // means the pipe is live, and the existing exit/no_token paths report that far
    // better than a blanket "unsupported" would.
    const firstOut = sa.noPty ? setTimeout(() => {
      if (!raw) finish({ ok: false, code: 'unsupported', reason: UNSUPPORTED_NO_PTY });
    }, firstOutputMs) : null;

    child.on('error', (e) => finish({
      ok: false, code: 'spawn_error',
      reason: `Could not start the token generator (${e && e.message ? e.message : 'spawn failed'}).`,
    }));

    child.on('exit', () => {
      // The buffer is final now, so this reading is the authoritative one — it
      // supersedes anything still waiting out its settle window.
      const token = parseToken(raw);
      if (token) finish({ ok: true, token });
      else finish({
        ok: false, code: 'no_token',
        reason: 'Authentication did not complete — no token was returned. Make sure you have a Claude subscription and authorize in the browser.',
      });
    });

    const timer = setTimeout(() => finish({
      ok: false, code: 'timeout',
      reason: 'Timed out waiting for authorization. Try again and complete the sign-in in your browser.',
    }), timeoutMs);

    const onAbort = () => finish({ ok: false, code: 'canceled', reason: 'Canceled.' });
    if (signal) {
      if (signal.aborted) return finish({ ok: false, code: 'canceled', reason: 'Canceled.' });
      signal.addEventListener('abort', onAbort, { once: true });
    }
  });
}

module.exports = { stripAnsi, renderScreen, parseToken, parseAuthorizeUrl, scriptArgs, commandExists, captureSetupToken };
