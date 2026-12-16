// THE TEAM PASSES. Local work spends its hosted workspace's team key without ever seeing it: the
// shell mints a member pass on the hosted server with the hosted sign-in
// (`POST /workspaces/{id}/team-pass/`) and hands it to the local backend with the host token
// (`POST /api/devtools/host/team-pass/`), which holds it in memory and spends it through the
// hosted model proxy. The local backend never calls the hosted server.
//
// ONE PASS PER WORKSPACE. The person may be in several hosted workspaces, and the agents of
// every one of them run on this computer whichever one the page shows, each on its own
// workspace's team keys. So the shell holds a pass for each workspace the person is an active
// member of, and the push names the active one (what the page shows) and the others beside it.
// A workspace the person left or was removed from is no longer pushed: the local backend stops
// its agents. Its pass is revoked.
//
// The passes go from the hosted answer to the local push and nowhere else: never to the page,
// a log or the disk. What is remembered on disk is the workspaces' ids and names
// (lib/cloudgate.js), so an offline push still names them; the team's rows noted for offline are
// lib/teamnote.js's.
//
// When: at sign-in, on cloud-changed (a switch, a hand-back), hourly, after the local backend
// starts again (it forgot), and soon again while offline. A pass with time left is not minted
// again unless what it carries moved since -- the team's keys, its model server's listing, its
// default harness or its GitHub: the hosted server caps live passes and mints per hour.
//
// PUSHED EVERY TIME, minted rarely. The local backend holds the passes in its one worker's
// memory, and its master replaces that worker under a running app (a crash, a stall): what it
// took an hour ago says nothing about what it holds now. So every refresh pushes what the shell
// holds, a worker boot in the backend's log (`WORKER_BOOT`) pushes it at once, and the push's
// answer says what the backend showed before (`held`) -- nothing, and the page reads again.
//
// Each hosted workspace is its own on this computer too: the local backend lists only the
// active one's rows. So when the one it holds changes (the first after it starts included), the
// app's page is told (`switched`, as cloud-changed) and its lists read again in place. Never a
// reload: that is the whole window going blank and drawing again.
//
// Electron-free like the rest of lib/.
const cloudgate = require('./cloudgate');
const { hostedOrigin } = require('./cloudroutes');
const { PARTITION, CHANGED } = require('./cloudview');

const HOUR = 3600e3;
const REMINT_BEFORE_MS = 2 * HOUR; // a pass with less left than this is replaced
const OFFLINE_RETRY_MS = 60e3;
const PUSH_RETRY_MS = [1000, 2000, 5000, 10000, 30000, 60000];
const PUSH_TIMEOUT_MS = 10000;
// gunicorn's master, each time it starts a worker (lib/supervisor.js forwards the backend's lines).
const WORKER_BOOT = 'Booting worker with pid';

const passPath = (id) => `/api/devtools/workspaces/${id}/team-pass/`;
const ref = (ws) => ({ id: ws.id, name: String(ws.name || ''), harness: ws.harness, ...(typeof ws.rev === 'string' && { rev: ws.rev }), ...(typeof ws.githubRev === 'string' && { githubRev: ws.githubRev }), ...(typeof ws.databasesRev === 'string' && { databasesRev: ws.databasesRev }) });

/**
 * `deps`: `appDir`, `baseUrl()` and `hostToken()` (the local backend), `admitted()` (the hosted
 * sign-in), `read(kind, id, wsId)` (lib/cloudread.js), `send(method, path, body)`
 * (cloudgate.hosted), `switched()` (the workspace the local backend shows changed), and
 * `fetch`, `log(line)`, `setTimeout`, `clearTimeout`.
 * Returns `{ refresh, signedOut, serverStatus, serverLog, holding, stop }`.
 */
function create(deps) {
  const held = new Map(); // workspace id -> { workspace, pass }: the passes this computer holds
  let body = null; // the last push, for a backend that started again
  let pushTimer = null;
  let nextTimer = null;
  let serverUp = false;
  let holds = null; // the active workspace id the local backend holds; a fresh one holds none
  let busy = Promise.resolve();

  const later = (fn, ms) => deps.setTimeout(fn, ms);
  const fresh = (pass) => Date.parse(pass.expires_at) - Date.now() > REMINT_BEFORE_MS;
  const live = (pass) => Date.parse(pass.expires_at) > Date.now();

  async function push(next, attempt = 0) {
    body = next;
    if (pushTimer) { deps.clearTimeout(pushTimer); pushTimer = null; }
    const base = deps.baseUrl();
    let ok = false;
    let held; // the workspace the backend showed before this push; undefined when it does not say
    if (base) {
      try {
        const res = await deps.fetch(`${base}/api/devtools/host/team-pass/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Varic-Host-Token': deps.hostToken() },
          body: JSON.stringify(next),
          signal: AbortSignal.timeout(PUSH_TIMEOUT_MS),
        });
        ok = res.ok;
        if (!ok) deps.log(`team pass: the local server answered HTTP ${res.status}`);
        else held = ((await res.json().catch(() => null)) || {}).held;
      } catch { /* not up yet: tried again below */ }
    }
    if (ok) {
      const id = next.workspace ? next.workspace.id : null;
      if (id !== holds || (held !== undefined && held !== id)) { holds = id; deps.switched(); }
      return;
    }
    if (body !== next) return;
    pushTimer = later(() => push(next, attempt + 1), PUSH_RETRY_MS[Math.min(attempt, PUSH_RETRY_MS.length - 1)]);
  }

  async function revoke(id) {
    const had = held.get(id);
    if (!had) return;
    held.delete(id);
    try { await deps.send('DELETE', passPath(id)); } catch { /* best effort: it expires */ }
  }

  function schedule(ms) {
    if (nextTimer) deps.clearTimeout(nextTimer);
    nextTimer = later(() => { nextTimer = null; serial(run); }, ms);
  }

  async function mint(workspace) {
    let res;
    try { res = await deps.send('POST', passPath(workspace.id), {}); } catch { res = null; }
    if (!res) return { reason: 'offline' };
    if (res.status === 403) return { reason: 'not_member' };
    if (!res.ok) {
      deps.log(`team pass: your Varic server did not mint one (HTTP ${res.status})`);
      return { reason: '' };
    }
    try { return { pass: await res.json() }; } catch { return { reason: '' }; }
  }

  // A pass carries the team's vendors as they were at its mint, and its model server's listing
  // (models and Test results). A team key or server added, removed or tested since (here, in
  // the hosted view, by a teammate) needs a new one, or local work spends what is gone and
  // cannot pick what passed. A list that cannot be read keeps the pass that still works.
  async function keysMoved(workspace, pass) {
    // The team's default harness changed (here or on the hosted page). Unknown on either side: no word.
    if (workspace.harness !== undefined && pass.harness && typeof pass.harness === 'object' && (pass.harness.id || null) !== workspace.harness) return true;
    // The same harness, edited (a team harness keeps its id): what it runs is the server's one
    // string, on the pass and on the workspace alike (`team_pass.harness_rev`). Either side
    // without one (an older server) says nothing.
    if (typeof workspace.rev === 'string' && typeof pass.harness_rev === 'string' && workspace.rev !== pass.harness_rev) return true;
    // The team's GitHub, which chat here reads through the server (`team_github.rev`, on the pass
    // and on the workspace alike): connected, renamed, refused or removed since the mint.
    if (typeof workspace.githubRev === 'string' && pass.github && typeof pass.github === 'object' && (pass.github.rev || '') !== workspace.githubRev) return true;
    // The team's databases, which chat and agents here query through the server (`team_databases.rev`).
    if (typeof workspace.databasesRev === 'string' && pass.databases && typeof pass.databases === 'object' && (pass.databases.rev || '') !== workspace.databasesRev) return true;
    // Both at once, on the workspace `run` just read from the server's list (no second ask).
    const [got, srv] = await Promise.all([deps.read('aiKeys', undefined, workspace), deps.read('endpoint', undefined, workspace)]);
    if (!got.data || !Array.isArray(got.data.keys) || got.error) return false;
    const now = new Set(got.data.keys.map((k) => k.provider).filter((p) => p !== 'subscription'));
    const had = new Set((pass.vendors || []).filter((v) => v !== 'endpoint'));
    if (now.size !== had.size || [...now].some((v) => !had.has(v))) return true;
    // A pass from a hosted server older than the listing (no `server`) cannot be compared on it:
    // reading that as "moved" would mint again on every refresh until the server throttles.
    if (pass.server === undefined) return false;
    if (!srv.data || srv.error) return false;
    const served = !!srv.data.connected;
    if (served !== (pass.vendors || []).includes('endpoint')) return true;
    // The server's one fingerprint of the listing, on the pass and on the read alike
    // (`team_pass.fingerprint`); a hosted server that sends none says nothing here.
    const minted = (pass.server || {}).fingerprint;
    const reads = srv.data.listing;
    return served && !!minted && !!reads && minted !== reads;
  }

  // One workspace's link: the pass held while it is fresh and its keys stand, else a new one.
  async function link(workspace) {
    const had = held.get(workspace.id);
    if (had && fresh(had.pass) && !(await keysMoved(workspace, had.pass))) return { workspace, pass: had.pass, reason: '' };
    const { pass, reason } = await mint(workspace);
    if (reason === 'offline') schedule(OFFLINE_RETRY_MS);
    // Refused a new one (throttled, unreachable) while the one held still works: keep it.
    if (!pass && reason !== 'not_member' && had && live(had.pass)) return { workspace, pass: had.pass, reason: '' };
    if (pass) held.set(workspace.id, { workspace, pass });
    else held.delete(workspace.id);
    return { workspace, pass: pass || null, reason: pass ? '' : reason };
  }

  async function run() {
    if (!deps.admitted()) return signedOutNow();
    const read = await deps.read('workspaces');
    if (!read.data) {
      if (read.signedIn === false && !read.error) return signedOutNow();
      held.clear();
      schedule(OFFLINE_RETRY_MS);
      const offline = (workspace) => ({ workspace, pass: null, reason: 'offline' });
      return push({ ...offline(cloudgate.lastWorkspace(deps.appDir)), others: cloudgate.lastOthers(deps.appDir).map(offline) });
    }
    const active = ref(read.data.active);
    const others = read.data.others.map(ref);
    cloudgate.remember(deps.appDir, true, active, others);
    schedule(HOUR);
    const listed = new Set([active, ...others].map((w) => w.id));
    for (const id of [...held.keys()]) if (!listed.has(id)) await revoke(id);
    // Every workspace at once: a team write waits on this, and each link is its own reads.
    const [first, ...rest] = await Promise.all([active, ...others].map(link));
    // Always: the backend's memory is not the shell's to assume (the header).
    return push({ ...first, others: rest });
  }

  async function signedOutNow() {
    for (const id of [...held.keys()]) await revoke(id);
    if (nextTimer) { deps.clearTimeout(nextTimer); nextTimer = null; }
    return push({ workspace: null, pass: null, reason: 'signed_out', others: [] });
  }

  // One at a time: a sign-out must revoke before the next mint.
  const serial = (fn) => { busy = busy.then(fn, fn); return busy; };

  // The backend holds nothing now: the last push again, and the page told once it is taken.
  const forgot = () => { holds = null; return body ? push(body) : Promise.resolve(); };

  return {
    refresh: () => serial(run),
    signedOut: () => serial(signedOutNow),
    // The hosted workspace the local backend holds now (what it tags rows with), null for none.
    holding: () => holds,
    // The local backend's status (lib/supervisor.js). On its way up again it holds nothing.
    serverStatus(status) {
      const was = serverUp;
      serverUp = status === 'up';
      return !was && serverUp ? forgot() : Promise.resolve();
    },
    // One line of a supervised process (lib/supervisor.js `log`). A new backend worker holds nothing.
    serverLog: ({ source, line }) => (source === 'backend' && String(line).includes(WORKER_BOOT) ? forgot() : Promise.resolve()),
    stop() {
      for (const t of [pushTimer, nextTimer]) if (t) deps.clearTimeout(t);
      pushTimer = null;
      nextTimer = null;
    },
  };
}

/** The pass for the real app: `cloud` is lib/cloudview.js's `install` result. */
function install(ctx, cloud) {
  const origin = hostedOrigin(ctx.apiUrl);
  const server = cloudgate.hosted(() => ctx.session.fromPartition(PARTITION), origin);
  return create({
    appDir: ctx.appDir,
    baseUrl: () => ctx.runtime && ctx.runtime.baseUrl,
    hostToken: () => ctx.hostToken,
    admitted: () => !!origin && cloud.admitted(),
    read: (kind, id, wsId) => cloud.read(kind, id, wsId),
    send: server.send,
    switched: () => ctx.send(CHANGED),
    fetch: (...args) => fetch(...args),
    log: (line) => ctx.log({ stream: 'stderr', line }),
    setTimeout: (fn, ms) => { const t = setTimeout(fn, ms); t.unref?.(); return t; },
    clearTimeout,
  });
}

module.exports = { create, install };
