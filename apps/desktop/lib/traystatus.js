// Pure formatter for the tray menu status line + title from a supervisor
// snapshot. No Electron — unit-tested under `node --test`.
//
// The server's snapshot key is `orchestrator` (lib/supervisor.js `snapshot` says why).

function statusLine(snapshot) {
  const status = (snapshot && snapshot.orchestrator && snapshot.orchestrator.status) || 'down';
  return `Server ${status === 'up' ? '●' : '○'} ${status}`;
}

function trayTitle(snapshot) {
  return snapshot && snapshot.orchestrator && snapshot.orchestrator.status === 'up' ? '●' : '';
}

module.exports = { statusLine, trayTitle };
