// THE TEAM'S LAST ANSWER, for offline. What the hosted server last said for each team read of a
// workspace (lib/cloudread.js `keep` kinds: its AI keys, its model server), so the page still
// draws the team's rows, marked with when, while the server cannot be reached.
//
// What it holds: per `${workspaceId}:${kind}`, `{ at, data }` -- the provider rows (names, never a
// key) and the model server's models and Test server results with its address removed
// (cloudread `keep`). Never a key, a token or an address. Forgotten at sign-out (lib/cloudgate.js
// `remember`).
//
// Electron-free like the rest of lib/.
const fs = require('fs');
const path = require('path');

const TEAM_FILE = 'cloud-team-last.json';

function readAll(appDir) {
  try {
    const all = JSON.parse(fs.readFileSync(path.join(appDir, TEAM_FILE), 'utf8'));
    return all && typeof all === 'object' ? all : {};
  } catch {
    return {};
  }
}

/** Note what the server answered for one team read of workspace `wsId`. Throws when the disk
 *  refuses: the caller decides what an unwritten note means. */
function rememberTeam(appDir, wsId, kind, data) {
  const all = { ...readAll(appDir), [`${wsId}:${kind}`]: { at: new Date().toISOString(), data } };
  fs.mkdirSync(appDir, { recursive: true });
  fs.writeFileSync(path.join(appDir, TEAM_FILE), `${JSON.stringify(all)}\n`);
}

/** `{ at, data }`: the last answer noted for that read, or null. */
function lastTeam(appDir, wsId, kind) {
  const got = readAll(appDir)[`${wsId}:${kind}`];
  return got && typeof got.at === 'string' && got.data && typeof got.data === 'object' ? got : null;
}

/** Whether any workspace's answer for `kind` is noted. */
function anyTeam(appDir, kind) {
  return Object.keys(readAll(appDir)).some((k) => k.endsWith(`:${kind}`));
}

/** Sign-out: nothing of the team is kept. */
function forgetTeam(appDir) {
  fs.rmSync(path.join(appDir, TEAM_FILE), { force: true });
}

module.exports = { TEAM_FILE, rememberTeam, lastTeam, anyTeam, forgetTeam };
