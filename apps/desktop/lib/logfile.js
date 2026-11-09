// Plain-text, terminal-like log file for the desktop app. Captures everything the
// debug panel sees (server/runner stdout+stderr + main.js diagnostics) so a
// crash is visible after the fact. Size-based ring (active + 2 rolled, ≈15MB:
// KEEP×MAX_BYTES plus at most one oversized in-flight line) + a 7-day age prune on
// init. Append-only, synchronous, never throws —
// logging must never break the app. SECURITY: this only ever writes the captured
// line/stream/source — NEVER env, spec, or process.env.
const fs = require('fs');
const path = require('path');

const MAX_BYTES = 5 * 1024 * 1024; // ~5MB per file before rotating
const KEEP = 3; // active + 2 rolled (.1, .2) → ≈15MB: KEEP×MAX_BYTES + one in-flight line
const MAX_FILES = KEEP; // alias
const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000; // prune any varic.log* older than 7d

let _logPath = '';

function init(appDir) {
  const logDir = path.join(appDir, 'logs');
  try {
    fs.mkdirSync(logDir, { recursive: true });
  } catch {
    /* best-effort */
  }
  _logPath = path.join(logDir, 'varic.log');
  _pruneStale(logDir);
}

function logFilePath() {
  return _logPath;
}

// Hygiene for idle installs: drop any varic.log* whose mtime is older than 7 days
// so month-old logs don't linger. The size ring is the real disk bound; this is just
// cleanup. Best-effort, never throws.
function _pruneStale(logDir) {
  try {
    const cutoff = Date.now() - MAX_AGE_MS;
    for (const name of fs.readdirSync(logDir)) {
      if (!name.startsWith('varic.log')) continue;
      const fp = path.join(logDir, name);
      try {
        if (fs.statSync(fp).mtimeMs < cutoff) fs.unlinkSync(fp);
      } catch {
        /* file vanished or stat failed — skip */
      }
    }
  } catch {
    /* dir unreadable — nothing to prune */
  }
}

// Rotate BEFORE appending so a single line never straddles the boundary. Ring of
// KEEP files: shift the oldest out (varic.log.{KEEP-1} is dropped), then .N→.N+1,
// down to varic.log→.1. renameSync replaces the target on POSIX.
function _rotateIfNeeded() {
  try {
    const st = fs.statSync(_logPath);
    if (st.size <= MAX_BYTES) return;
  } catch {
    return; // no file yet — nothing to rotate
  }
  // .1 .. .(KEEP-1) are the rolled slots; oldest is .(KEEP-1).
  for (let i = KEEP - 1; i >= 1; i--) {
    const src = i === 1 ? _logPath : `${_logPath}.${i - 1}`;
    const dst = `${_logPath}.${i}`;
    try {
      fs.renameSync(src, dst); // i===KEEP-1 → oldest is overwritten/dropped
    } catch {
      /* a slot may not exist yet — skip it */
    }
  }
}

// entry = { source, stream, line, ts }. We read ONLY those fields — never the whole
// object, never env. A missing source → 'system'; missing stream → 'stdout'.
function appendLog(entry) {
  if (!_logPath) return;
  const ts = entry.ts == null ? Date.now() : entry.ts;
  const line =
    new Date(ts).toISOString() +
    ' [' +
    (entry.source || 'system') +
    '/' +
    (entry.stream || 'stdout') +
    '] ' +
    entry.line +
    '\n';
  try {
    _rotateIfNeeded();
    fs.appendFileSync(_logPath, line);
  } catch {
    /* never let logging break the app */
  }
}

// The single sink for log entries: persist to the on-disk file AND push to the renderer.
// Lifted out of main.js when the file hit its 500-line ceiling — the body belongs here
// anyway, beside the append it wraps, and `send` is injected so this module stays
// Electron-free and unit-testable like every other sibling.
//
// Supervisor entries arrive enriched ({ source, stream, line, ts }); main.js's own
// diagnostics arrive as { stream, line } — normalize them to source:'system', ts:now so the
// file captures everything the UI sees. SECURITY: only ever the captured line/stream/source
// — never env, spec, or process.env.
//
// '[llm] '-prefixed lines (the server's model-exchange transparency log) re-source to
// 'llm' with the prefix stripped BEFORE file/IPC, so the drawer's source dropdown picks the
// new source up dynamically.
function forwardLog(entry, { resolveLlmSource, send }) {
  const resolved = resolveLlmSource(entry);
  const normalized = {
    source: resolved.source || 'system',
    stream: resolved.stream || 'stdout',
    line: resolved.line,
    ts: resolved.ts || Date.now(),
  };
  appendLog(normalized);
  send('log', normalized);
}

module.exports = { init, appendLog, forwardLog, logFilePath, MAX_BYTES, KEEP, MAX_FILES, MAX_AGE_MS };
