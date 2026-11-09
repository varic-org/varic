// The organisation's managed server (lib/server.js, step 1): a value only an administrator can
// set, read per platform. Returns the raw string, '' when none is set, or UNREADABLE when a policy
// is there but cannot be read — which lib/server.js treats like any broken policy: LOCKED, on no
// server. A policy an administrator did set must never quietly unlock the app. Never throws.
//
// macOS reads the MANAGED plist, not `systemPreferences.getUserDefault`: user defaults merge in
// whatever the user wrote with `defaults write`, so the user could lock their own app to any
// server. What an MDM profile installs lands under /Library/Managed Preferences (root-owned,
// written by mdmclient): first `<user>/<bundle id>.plist`, then the machine-wide one. `plutil`
// (in every macOS) turns the plist into JSON, so no native module is needed.
//
// Windows: `reg query` exits non-zero both when the key is absent and when it fails, and the two
// cannot be told apart from here — so a failed query is "none set".
//
// Electron-free: the platform, the user, the env and every reader are arguments.
const fs = require('fs');
const os = require('os');
const path = require('path');
const childProcess = require('child_process');

const KEY = 'VaricServer';
const MANAGED_DIR = '/Library/Managed Preferences';
const POLICY_FILE = '/etc/varic/policy.json';
const TIMEOUT_MS = 3000;
// Not a server address by construction, so lib/server.js refuses it like any bad value.
const UNREADABLE = '(managed setting present but unreadable)';

function readPlist(file, { exists = fs.existsSync, run = childProcess.execFileSync } = {}) {
  if (!exists(file)) return null;
  try {
    return JSON.parse(run('/usr/bin/plutil', ['-convert', 'json', '-o', '-', file], { encoding: 'utf8', timeout: TIMEOUT_MS }));
  } catch {
    return UNREADABLE;
  }
}

function fromMac({ bundleId, user, plist }) {
  if (!bundleId) return '';
  for (const file of [path.posix.join(MANAGED_DIR, user, `${bundleId}.plist`), path.posix.join(MANAGED_DIR, `${bundleId}.plist`)]) {
    const data = plist(file);
    if (data === UNREADABLE) return UNREADABLE;
    if (!data || data[KEY] === undefined) continue;
    return typeof data[KEY] === 'string' ? data[KEY] : UNREADABLE;
  }
  return '';
}

function fromWindows({ env, run }) {
  const reg = path.win32.join(env.SystemRoot || 'C:\\Windows', 'System32', 'reg.exe');
  let out;
  try {
    out = run(reg, ['query', 'HKLM\\Software\\Policies\\Varic', '/v', 'Server'], { encoding: 'utf8', windowsHide: true, timeout: TIMEOUT_MS });
  } catch {
    return '';
  }
  const m = /^\s*Server\s+REG_(?:EXPAND_)?SZ\s+(.*?)\s*$/m.exec(out);
  return m ? m[1] : '';
}

function fromLinux({ readFile }) {
  let text;
  try {
    text = readFile(POLICY_FILE, 'utf8');
  } catch (e) {
    return e && e.code === 'ENOENT' ? '' : UNREADABLE;
  }
  try {
    const policy = JSON.parse(text);
    if (!policy || typeof policy !== 'object') return UNREADABLE;
    if (policy.server === undefined) return '';
    return typeof policy.server === 'string' ? policy.server : UNREADABLE;
  } catch {
    return UNREADABLE;
  }
}

function readManaged({ platform = process.platform, bundleId, user, env = process.env, plist = readPlist, run = childProcess.execFileSync, readFile = fs.readFileSync } = {}) {
  try {
    if (platform === 'darwin') return fromMac({ bundleId, user: user || os.userInfo().username, plist });
    if (platform === 'win32') return fromWindows({ env, run });
    return fromLinux({ readFile });
  } catch {
    return UNREADABLE;
  }
}

module.exports = { KEY, MANAGED_DIR, POLICY_FILE, UNREADABLE, readManaged, readPlist };
