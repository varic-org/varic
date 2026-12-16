// What the local page READS from the hosted server, fetched HERE with the cloud view's
// partition cookies. Only the rows go back — never a cookie or a token. lib/cloudview.js owns
// the sign-in state this consults; lib/cloudwrite.js is the other direction.
//
// Electron-free like the rest of lib/.
const cloudgate = require('./cloudgate');
const cloudkeys = require('./cloudkeys');
const teamnote = require('./teamnote');
const paint = require('./cloudview-paint');
const { NOT_HTTPS } = require('./cloudroutes');
const { fromAppPage } = require('./sender');

const CHANNELS = { projects: 'cloud-projects', read: 'cloud-read', account: 'cloud-account' };
const FETCH_TIMEOUT_MS = 8000;
// A page read of the team's rows that HAS a last-seen answer to fall back on gives up sooner: a
// slow server (a 502 the front door takes seconds to give) shows as offline, never as live rows
// that are not. With nothing noted yet, or for the team pass's own reads, the full wait.
const KEEP_TIMEOUT_MS = 2500;
const NOTE_EVERY_MS = 60e3;
const NOT_A_READ = 'That is not something the app reads from your Varic server.';
const NO_WORKSPACE = 'You are in no workspace on your Varic server yet.';
const WORKSPACES = '/api/devtools/workspaces/';

// What the page may read, by name. The path is built HERE, from the active hosted workspace
// where it needs one (`ws`), never from anything the page sent. `scoped` reads answer 403 to a
// signed-in person the workspace refuses — that is a refusal, not a sign-out. `keep`: the last
// answer is noted (lib/teamnote.js) and handed back, with `error` and `at`, while the
// server cannot be reached. `own`: no workspace in the path (a Test server run answers only
// the person who started it). `after`: a whole number the page names, the rows after it.
const KINDS = {
  projects: { noun: 'projects', path: () => '/api/devtools/projects/', rows: true, own: true },
  agents: { noun: 'agents', path: (ws) => `/api/agents/?workspace_id=${ws.id}`, rows: true, scoped: true },
  aiKeys: { noun: 'AI providers', path: (ws) => `${WORKSPACES}${ws.id}/ai-keys/`, scoped: true, keep: true },
  // The team's model server (My model): host, models and their Test server results, never the key.
  endpoint: { noun: 'model server', path: (ws) => `${WORKSPACES}${ws.id}/endpoint/`, scoped: true, keep: true },
  // Settings › About for workspace admins: the operator's private-network allowlist and each server's public IP (R797).
  serverNetwork: { noun: 'server network', path: (ws) => `${WORKSPACES}${ws.id}/server-network/`, scoped: true },
  // The workspace's team harnesses (lib/cloudkeys.js writes them): `pick` hands the page those rows alone.
  teamHarnesses: { noun: 'harnesses', path: (ws) => `/api/devtools/harnesses/?workspace_id=${ws.id}`, scoped: true, pick: cloudkeys.teamRows },
  endpointRun: { noun: 'test results', path: (_ws, id, after) => `/api/devtools/endpoint/checks/${id}/?after=${after}`, scoped: true, id: true, after: true, own: true },
  workspace: { noun: 'workspaces' },
  // Every workspace the person is an active member of: `{ active, others }` (lib/teampass.js).
  workspaces: { noun: 'workspaces' },
  // The landing chat's hosted copies (lib/cloudchat.js writes them): `messages` names one.
  conversations: { noun: 'chats', path: (ws) => `${WORKSPACES}${ws.id}/conversations/`, rows: true, scoped: true },
  messages: { noun: 'messages', path: (ws, id) => `${WORKSPACES}${ws.id}/conversations/${id}/messages/`, scoped: true, id: true },
  // The Cloud Slack connection's status (never a token), for the Agents page's read-only card.
  slack: { noun: 'Slack connection', path: (ws) => `/api/agents/slack/?workspace_id=${ws.id}`, scoped: true },
  // Workspace settings › Branches & PRs, trackers included. `role`: the person's in that
  // workspace rides on `workspace` (only an admin may save it).
  naming: { noun: 'naming', path: (ws) => `${WORKSPACES}${ws.id}/naming/`, scoped: true, role: true },
};
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

const member = (w) => w && w.status === 'active' && Number.isSafeInteger(w.id) && w.id > 0;
const ref = (w) => ({ id: w.id, name: String(w.name || '') });
// A workspace as the team pass needs it: `harness`, its default's id, and `rev`, what that
// harness runs (`harness_rev`; absent from an older server), so a change made on the hosted page
// or by a teammate -- another default, or an edit of this one -- mints its pass again (lib/teampass.js).
// `githubRev` does the same for the team's GitHub (`github_rev`), which chat here reads through the server,
// and `databasesRev` for the team's databases (`databases_rev`), which chat and agents here query through it.
const withHarness = (w) => ({ ...ref(w), harness: w.harness_id || null, ...(typeof w.harness_rev === 'string' && { rev: w.harness_rev }), ...(typeof w.github_rev === 'string' && { githubRev: w.github_rev }), ...(typeof w.databases_rev === 'string' && { databasesRev: w.databases_rev }) });
// What is noted for offline: the rows less any address -- the team's server is shown by name.
const keep = (body) => {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return body;
  const { host, ...rest } = body;
  return rest;
};

/** The workspace the server marks active: the session's, else the one a write would land in. */
function active(rows) {
  return rows.find((w) => member(w) && w.is_active) || null;
}

/**
 * Register the read channels and return `{ projects, read }`. `view` is what lib/cloudview.js
 * knows: `origin`, `ses()` (the partition's session), `server` (cloudgate.hosted), `admitted()`,
 * `remember(signedIn)`, and `ended()` — the session ended while the app was open: the gate.
 */
function install(ctx, ipcMain, view) {
  const { origin, ses, server, admitted, remember, ended, moved = () => {} } = view;

  // One GET with the partition's cookies: `{ body }`, or `{ answer }` for the page.
  async function get(pathname, { noun, scoped = false }, timeout = FETCH_TIMEOUT_MS) {
    let res;
    try {
      res = await ses().fetch(`${origin}${pathname}`, {
        credentials: 'include', redirect: 'error', headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(timeout),
      });
    } catch {
      return { answer: { signedIn: false, error: cloudgate.UNREACHABLE } };
    }
    // A server answering 5xx (the front door up, the app behind it down) is as unreachable as
    // one that does not answer: offline rules, the team's last answer included.
    if (res.status >= 500) return { answer: { signedIn: false, error: cloudgate.UNREACHABLE } };
    if (res.status === 401 || (res.status === 403 && !scoped)) {
      if (admitted()) ended();
      return { answer: { signedIn: false } };
    }
    let body = null;
    try { body = res.ok ? await res.json() : null; } catch { /* not JSON */ }
    if (!body || typeof body !== 'object') return { answer: { signedIn: false, error: `Your Varic server did not list its ${noun} (HTTP ${res.status}).` } };
    return { body };
  }

  // `{ signedIn, rows? | data?, error? }`: rows for a list, data for one record. `wsId`, from
  // main alone (never the page's ask): a scoped read of that workspace, one the person is an
  // active member of, instead of the active one (lib/teampass.js, a pass per workspace). A
  // workspace OBJECT is one main just read from the server's own list (`workspaces`): its
  // membership is not asked again.
  async function read(kind, id, wsId, after) {
    if (typeof kind !== 'string' || !Object.hasOwn(KINDS, kind)) return { signedIn: false, error: NOT_A_READ };
    if (KINDS[kind].id ? !(typeof id === 'string' && UUID.test(id)) : id !== undefined) return { signedIn: false, error: NOT_A_READ };
    if (KINDS[kind].after ? !(Number.isSafeInteger(after) && after >= 0) : after !== undefined) return { signedIn: false, error: NOT_A_READ };
    if (!origin) return { signedIn: false, error: NOT_HTTPS };
    if (!admitted()) return { signedIn: false };
    const spec = KINDS[kind];
    // Offline, a `keep` read answers what the server last said, marked with when.
    const last = (w, answer) => {
      const got = spec.keep && answer.error === cloudgate.UNREACHABLE && w ? teamnote.lastTeam(ctx.appDir, w.id, kind) : null;
      return got ? { signedIn: true, data: got.data, at: got.at, error: answer.error, workspace: { id: w.id, name: String(w.name || '') } } : answer;
    };
    const vetted = wsId && typeof wsId === 'object' && Number.isSafeInteger(wsId.id) ? wsId : null;
    const wsNum = vetted ? vetted.id : wsId;
    const noted = cloudgate.lastWorkspace(ctx.appDir);
    const fast = spec.keep && wsNum === undefined;
    const timeout = fast && teamnote.anyTeam(ctx.appDir, kind) ? KEEP_TIMEOUT_MS : FETCH_TIMEOUT_MS;
    let ws = vetted && !['workspace', 'workspaces'].includes(kind) ? ref(vetted) : null;
    if (!spec.own && !ws) {
      const got = await get(WORKSPACES, KINDS.workspace, timeout);
      if (got.answer) return last(wsNum === undefined ? noted : { id: wsNum }, got.answer);
      const rows = Array.isArray(got.body) ? got.body : [];
      ws = wsNum === undefined ? active(rows) : rows.find((w) => member(w) && w.id === wsNum) || null;
      if (!ws) return { signedIn: true, error: NO_WORKSPACE };
      if (kind === 'workspace') {
        remember(true);
        return { signedIn: true, data: { id: ws.id, name: String(ws.name || ''), harness_name: ws.harness_name || null } };
      }
      if (kind === 'workspaces') {
        remember(true);
        return { signedIn: true, data: { active: withHarness(ws), others: rows.filter((w) => member(w) && w.id !== ws.id).map(withHarness) } };
      }
    }
    const got = await get(spec.path(ws, id, after), spec, fast && teamnote.lastTeam(ctx.appDir, ws.id, kind) ? KEEP_TIMEOUT_MS : FETCH_TIMEOUT_MS);
    if (got.answer) return last(ws, got.answer);
    if (spec.rows && !Array.isArray(got.body)) return { signedIn: false, error: `Your Varic server did not list its ${spec.noun} (HTTP 200).` };
    remember(true);
    if (spec.keep) {
      const was = teamnote.lastTeam(ctx.appDir, ws.id, kind);
      // The page's own read finding the team's rows changed since the last answer (a teammate,
      // the hosted page): the team pass is minted again (`moved`). The pass's own reads (`wsId`)
      // only note.
      const kept = keep(got.body);
      // Written when it changed, else at most once a minute (so "last seen" stays true): a read
      // every few seconds is not a disk write each time.
      const changed = !was || JSON.stringify(was.data) !== JSON.stringify(kept);
      let written = false;
      if (changed || !(Date.now() - Date.parse(was.at) < NOTE_EVERY_MS)) {
        try { teamnote.rememberTeam(ctx.appDir, ws.id, kind, kept); written = true; } catch { /* a note for offline; the answer stands */ }
      }
      // Only a change that was noted: an unwritable note would read "changed" on every read, and
      // each re-mint makes the page read again -- a loop.
      if (wsNum === undefined && was && changed && written) moved();
      return { signedIn: true, data: got.body, workspace: ref(ws) };
    }
    if (spec.pick) {
      const data = spec.pick(got.body);
      return data ? { signedIn: true, data, workspace: ref(ws) } : { signedIn: false, error: `Your Varic server did not list its ${spec.noun} (HTTP 200).` };
    }
    if (spec.role) return { signedIn: true, data: got.body, workspace: { ...ref(ws), role: String(ws.role || '') } };
    return spec.rows ? { signedIn: true, rows: got.body } : { signedIn: true, data: got.body };
  }

  // The hosted project list, in the shape `cloudProjects` has always had.
  async function projects() {
    if (origin && admitted()) paint.ask(ctx); // the list is drawn as the local page is: its look is the one to keep
    const { signedIn, rows, error } = await read('projects');
    if (!rows?.length) return { signedIn, projects: [], ...(error ? { error } : {}) };
    // The server lists every workspace's projects; only the active one's belong here (R620).
    const ws = await read('workspace');
    if (!ws.data) return { signedIn: ws.signedIn, projects: [], ...(ws.error ? { error: ws.error } : {}) };
    return { signedIn, projects: rows.filter((p) => p.workspace_id === ws.data.id) };
  }

  const fromMain = fromAppPage(ctx); // the app's own page and nothing else (lib/sender.js)
  ipcMain.handle(CHANNELS.projects, (event) => (fromMain(event) ? projects() : { signedIn: false, projects: [] }));
  // `{ kind, id?, after? }`: only what the page itself put on the ask is read.
  ipcMain.handle(CHANNELS.read, (event, ask) => {
    if (!fromMain(event)) return { signedIn: false };
    if (!ask || typeof ask !== 'object') return { signedIn: false, error: NOT_A_READ };
    const own = (key) => (Object.hasOwn(ask, key) ? ask[key] : undefined);
    return read(own('kind'), own('id'), undefined, own('after'));
  });
  // Who is signed in to the hosted server: { email, name, workspace } or null. Nothing else.
  // Offline, the workspace last active (cloudgate `lastWorkspace`).
  ipcMain.handle(CHANNELS.account, (event) => (fromMain(event) && admitted() && origin ? server.account(cloudgate.lastWorkspace(ctx.appDir)) : null));
  return { projects, read };
}

module.exports = { install, CHANNELS };
