// The local backend's database is brought up to this app's schema before its server starts
// (./django.js). `desktop_migrate` is `migrate` behind the two checks an installed app's data
// needs (services/backend/core/schema_guard.py): it exits REFUSED, having written one whole
// sentence to stderr and changed nothing, when the data was written by a newer app or could
// not be copied first.
const { spawn } = require('child_process');

const MIGRATE_ARGS = ['manage.py', 'desktop_migrate'];
const REFUSED = 3;
const MIGRATE_TIMEOUT_MS = 180000;

// `manage.py desktop_migrate` to completion. Resolves, never rejects:
// { ok, code, timedOut, stopped, tail } — `tail` is the end of stderr, for the log. `signal`
// aborting ends the child (SIGTERM: SQLite rolls the open migration back) and is `stopped`.
function runMigrate({ python, cwd, env, timeoutMs = MIGRATE_TIMEOUT_MS, spawnFn = spawn, signal }) {
  return new Promise((resolve) => {
    let tail = '';
    let timedOut = false;
    let timer = null;
    let settled = false;
    const stopped = () => !!signal && signal.aborted;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve({ timedOut, tail, ...result, stopped: stopped(), ok: result.ok && !stopped() });
    };
    if (stopped()) return finish({ ok: false, code: null });
    let proc;
    try {
      proc = spawnFn(python, MIGRATE_ARGS, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'] });
    } catch (e) {
      return finish({ ok: false, code: null, tail: e.message });
    }
    if (signal) signal.addEventListener('abort', () => { try { proc.kill('SIGTERM'); } catch { /* already gone */ } }, { once: true });
    proc.stdout.resume();
    proc.stderr.on('data', (d) => { tail = (tail + d).slice(-4000); });
    timer = setTimeout(() => {
      timedOut = true;
      try { proc.kill('SIGKILL'); } catch { /* already gone */ }
    }, timeoutMs);
    proc.on('error', (e) => finish({ ok: false, code: null, tail: `${tail}${e.message}` }));
    proc.on('close', (code) => finish({ ok: code === 0 && !timedOut, code }));
  });
}

module.exports = { MIGRATE_ARGS, REFUSED, runMigrate };
