// Pure formatter for the tray menu status line + title from a supervisor
// snapshot. No Electron — unit-tested under `node --test`.
//
// The server's snapshot key is `orchestrator` (lib/supervisor.js `snapshot` says why).

// The box agent ('box:<id>') is a child beside the runners, not one of them.
function runnerCount(snapshot) {
  return Object.keys(snapshot.runners || {}).filter((key) => !key.startsWith('box:')).length;
}

function statusLine(snapshot) {
  if (!snapshot || !snapshot.orchestrator) return 'Server ○ down · 0 runners';
  const status = snapshot.orchestrator.status || 'down';
  const count = runnerCount(snapshot);
  const glyph = status === 'up' ? '●' : '○';
  const word = count === 1 ? 'runner' : 'runners';
  return `Server ${glyph} ${status} · ${count} ${word}`;
}

function trayTitle(snapshot) {
  return snapshot && snapshot.orchestrator && snapshot.orchestrator.status === 'up' ? '●' : '';
}

module.exports = { statusLine, trayTitle };
