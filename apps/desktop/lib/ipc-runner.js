// Body of the `runner-control` IPC handler: start/stop/restart for ONE project's
// runner child (the in-app Runner panel), not the global start/stop/restart. The
// registration stays in main.js (docs/CONTRIBUTING.md §3b).
//
// It RETURNS the fresh snapshot instead of storing it: `lastSnapshot` is main.js's
// write, and a sibling that assigned its own copy would leave main.js's stale — a
// late-bound view fixes READS, not WRITES. The tray refresh and the 'status' send
// belong to that same write, so they stay there too.
//
// Never throws across the IPC boundary — every failure comes back as { ok:false,
// error } with a string the user reads.
async function runnerControl(ctx, { projectId, action } = {}) {
  const pid = typeof projectId === 'string' ? Number(projectId) : projectId;
  if (!Number.isInteger(pid) || pid <= 0) return { ok: false, error: 'Invalid projectId.' };
  const supervisor = ctx.supervisor;
  if (!supervisor) return { ok: false, error: 'Services not running.' };
  if (!supervisor.runners.has(pid)) return { ok: false, error: 'No runner for this project.' };
  try {
    if (action === 'start') supervisor.startRunner(pid);
    else if (action === 'stop') await supervisor.stopRunner(pid);
    else if (action === 'restart') await supervisor.restartRunner(pid);
    else return { ok: false, error: `Unknown action: ${action}` };
  } catch (e) {
    return { ok: false, error: e && e.message ? e.message : String(e) };
  }
  return { ok: true, snapshot: supervisor.snapshot() };
}

module.exports = { runnerControl };
