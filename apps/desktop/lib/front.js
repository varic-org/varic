// Which side was in front: this computer's page or the team server's. Kept in the server's own
// profile dir, so the next launch opens where the person left (lib/workspaces.js `reopen`). Which
// workspace that was, each side's own backend remembers.
const fs = require('fs');
const path = require('path');

const FILE = 'front.json';
const idOf = (v) => (Number.isSafeInteger(v) && v > 0 ? v : null);

/** `{ cloud, workspace }`. `workspace`: the one a link asked for, not opened yet, else null. */
function read(dir) {
  try {
    const was = JSON.parse(fs.readFileSync(path.join(dir, FILE), 'utf8')) || {};
    return { cloud: was.cloud === true, workspace: idOf(was.workspace) };
  } catch {
    return { cloud: false, workspace: null };
  }
}

/** Never throws: an unwritable profile opens on this computer's page next time. */
function write(dir, { cloud, workspace = null }) {
  const was = read(dir);
  const next = { cloud: !!cloud, workspace: cloud ? idOf(workspace) : null };
  if (was.cloud === next.cloud && was.workspace === next.workspace) return;
  try {
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, FILE), `${JSON.stringify(next)}\n`);
  } catch { /* see above */ }
}

module.exports = { read, write, idOf, FILE };
