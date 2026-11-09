// Bodies of the two on-disk-log IPC handlers: reveal the log file in the OS file
// manager, and gzip+base64 it for the feedback "Attach app logs" flow. Split out
// of main.js (docs/CONTRIBUTING.md §3b); the registrations stay there.
//
// Neither reads main-process STATE — logfile.js owns the path. `shell` arrives
// through ctx rather than a `require('electron')`, so this module stays requirable
// under a plain `node --test` like the rest of lib/.
const path = require('path');
const fs = require('fs');
const zlib = require('zlib');

const logfile = require('./logfile');

// Gzip+base64 the on-disk logs for the feedback "Attach app logs" flow. Bundles the
// WHOLE current varic.log + its previous rotation (varic.log.1), oldest first. Size
// backstop (base64 ≈ a few hundred KB normally): over the cap → drop .log.1 and send
// only varic.log; still over → keep only the LAST ~1.4MB of RAW bytes and re-gzip that,
// so the blob stays a VALID gzip of the most-recent log tail (truncating the base64
// would strip the gzip header → undecodable). We NEVER post an unbounded blob. Never
// throws across the IPC boundary — always resolves the object.
const LOG_B64_SOFT_CAP = 2_000_000; // ~2MB of base64
// Worst case (incompressible → gzip≈raw, base64≈1.34×): 1.4MB raw → ≤~1.88MB base64, under cap.
const LOG_RAW_TAIL_CAP = 1_400_000;

// Reveal the on-disk log file in the OS file manager. The file may not exist yet
// (nothing logged) — create it empty first so showItemInFolder has a target; fall
// back to opening the logs dir if even that fails.
function revealLogFile(ctx) {
  const p = logfile.logFilePath();
  try {
    if (!fs.existsSync(p)) fs.writeFileSync(p, '');
    ctx.shell.showItemInFolder(p);
    return { ok: true, path: p };
  } catch (e) {
    try {
      ctx.shell.openPath(path.dirname(p));
      return { ok: true, path: path.dirname(p) };
    } catch {
      return { ok: false, error: e && e.message };
    }
  }
}

function getLogBundle() {
  try {
    const p = logfile.logFilePath();
    if (!p) return { ok: false, error: 'No log file.' };
    const readIf = (fp) => { try { return fs.readFileSync(fp); } catch { return null; } };
    const primary = readIf(p);
    if (primary == null) return { ok: false, error: 'Log file not found.' };
    const prev = readIf(`${p}.1`);

    // Whole current log + previous rotation, chronological (rolled first, then active).
    let raw = prev != null ? Buffer.concat([prev, primary]) : primary;
    let data = zlib.gzipSync(raw).toString('base64');
    // Backstop 1: over the cap → drop the rolled file, re-bundle just the active log.
    if (data.length > LOG_B64_SOFT_CAP && prev != null) {
      raw = primary;
      data = zlib.gzipSync(raw).toString('base64');
    }
    // Backstop 2: still over → keep only the last ~1.4MB of RAW bytes and re-gzip, so the
    // result is a decodable gzip (base64 tail-truncation would drop the 1f8b header).
    if (data.length > LOG_B64_SOFT_CAP) {
      raw = raw.subarray(raw.length - LOG_RAW_TAIL_CAP);
      data = zlib.gzipSync(raw).toString('base64');
    }
    return { ok: true, data, bytes: raw.length };
  } catch (e) {
    return { ok: false, error: e && e.message ? e.message : String(e) };
  }
}

module.exports = { LOG_B64_SOFT_CAP, LOG_RAW_TAIL_CAP, revealLogFile, getLogBundle };
