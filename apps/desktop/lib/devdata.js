// Where the app keeps its durable state, packaged and from source. The main.js block that
// calls this carries the WHY; this file is the rule, kept pure so it is testable without Electron.
//
// The suffix is overridable (VARIC_DEV_DATA_SUFFIX, default '-dev') because Electron's
// requestSingleInstanceLock() is keyed on the userData dir: two worktrees sharing one
// dir means the second app quits on launch instead of opening a window.
//
// Do NOT isolate by varying app.setName or the bundle id instead. On macOS safeStorage
// derives its keychain key from the app name, so a rename silently invalidates every
// secret the app has already sealed. Vary userData only — the lock follows it for free.
//
// A SUFFIX, never an absolute path: a suffix cannot be typo'd into the real app's own
// dir, an absolute path can. A separator or `..` would defeat that, so both are refused
// LOUDLY — a dev run that quietly writes somewhere other than where you told it is
// worse than one that dies naming the variable.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const DEFAULT_DEV_DATA_SUFFIX = '-dev';
// Every profile ends in this. The dir WITHOUT it — the installed app's plain userData, and a
// source run's `-dev` — is where an app from before the Django backend kept its data (sealed
// secrets named by project id, a registry, a database). That data is never opened, moved or
// imported, and a dir of our own is what guarantees it: this backend numbers its projects
// from 1 again.
const BACKEND_SUFFIX = '-backend';

function devDataSuffix(env = process.env) {
  const raw = env && env.VARIC_DEV_DATA_SUFFIX;
  if (typeof raw !== 'string' || !raw.trim()) return DEFAULT_DEV_DATA_SUFFIX;
  const suffix = raw.trim();
  if (/[/\\]/.test(suffix) || suffix.includes('..')) {
    throw new Error(
      'VARIC_DEV_DATA_SUFFIX must be a plain sibling suffix — no path separator, no ".." '
      + `(got ${JSON.stringify(raw)}). Try something like "-dev-myworktree".`
    );
  }
  return suffix;
}

// Always a SIBLING of the real dir, never inside it.
function devDataDir(userData, env = process.env) {
  return userData + devDataSuffix(env) + BACKEND_SUFFIX;
}

// The BASE dir: `<userData>-backend` packaged, `<userData><suffix>-backend` from source. It is
// userData while the single-instance lock is taken (lib/deeplink.js), so there is one lock per
// install whichever server is chosen, and it holds server.json (lib/server.js). No server's
// data lives in it: that is `serverDir`'s.
function applyDevProfile({ app, env = process.env, packaged = app.isPackaged } = {}) {
  const userData = app.getPath('userData');
  const dir = packaged ? userData + BACKEND_SUFFIX : devDataDir(userData, env);
  try { fs.mkdirSync(dir, { recursive: true }); } catch { /* Electron reports a profile dir it cannot make */ }
  app.setPath('userData', dir);
  return dir;
}

// One whole profile per server, a sibling of the base: its cookies, sign-in, config, install
// secret, UI cache and SQLite database. Named by a hash of the origin, so no server's address
// can shape a path. The same rule for every server, the build's default included: a profile
// belongs to the server, not to the build, so a server's data is found again from any build.
function serverDir(base, origin) {
  // No server (an unusable managed setting): one fixed profile, not a hash of "null".
  if (!origin) return `${base}-s-none`;
  return `${base}-s-${crypto.createHash('sha256').update(String(origin)).digest('hex').slice(0, 12)}`;
}

// Point userData and sessionData at the chosen server's profile, and return it.
function useServerProfile(app, dir) {
  app.setPath('userData', dir);
  app.setPath('sessionData', path.join(dir, 'session'));
  // Made HERE: on a profile's first launch Chromium's network service starts before this dir exists and then keeps nothing for that run (no Cookies file, so a first-launch sign-in is lost).
  try { fs.mkdirSync(path.join(dir, 'session'), { recursive: true }); } catch { /* Electron reports a profile dir it cannot make */ }
  return dir;
}

// Is `dir` a server's own profile, as `serverDir` names one?
const isServerDir = (dir) => /-backend-s-(?:[0-9a-f]{12}|none)$/.test(String(dir));

// The base dir still holding an app's data from before per-server profiles (its database or its
// browser profile). Never opened or moved — an upgrade starts fresh — only named in the log, so
// it can be found.
const hasOldProfile = (base) => ['backend', 'session'].some((name) => fs.existsSync(path.join(base, name)));

module.exports = { DEFAULT_DEV_DATA_SUFFIX, BACKEND_SUFFIX, devDataSuffix, devDataDir, applyDevProfile, serverDir, useServerProfile, isServerDir, hasOldProfile };
