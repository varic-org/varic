// What the app's own page may CHANGE on the hosted server: a cloud project's name, the project
// itself (Edit and Delete on its card), which workspace is active (the header switcher), the
// landing chat's saved text (lib/cloudchat.js: sync, delete, share, copy), and the team's AI
// keys and model server (lib/cloudkeys.js). lib/cloudview.js reads the list; this
// is the other direction, and it is deliberately not a way to call the hosted API.
//
// The page names an ACTION and a project id. The request — method, path, body — is built
// HERE from that (`request`), the id only ever as a whole positive number, so the page cannot
// name a path, a method or a field: there are three project requests this file can send and no fourth, plus cloudchat's table.
// A delete may name what the project's agents do (`agents`, one of AGENT_CHOICES): the server
// asks (409) when it has some, and that ask comes back as `agents: true`, never its body.
// It is sent with the partition's cookies and CSRF token (lib/cloudgate.js `send`), exactly
// as the hosted page sends it, and what goes back is `{ ok }` or one sentence — never a
// cookie, a token or the server's body. The server decides who may: only a project's owner.
//
// Electron-free like the rest of lib/.
const cloudchat = require('./cloudchat');
const cloudgate = require('./cloudgate');
const cloudkeys = require('./cloudkeys');
const { hostedOrigin, PARTITION, NOT_HTTPS, SIGN_IN_FIRST } = require('./cloudview');
const { fromAppPage } = require('./sender');

const CHANNEL = 'cloud-project-write';
const NOT_A_CHANGE = 'That is not a change the app can make to a cloud project.';
// services/backend/devtools/models/projects/project.py: `name` is 200 characters.
const NAME_MAX = 200;
// services/backend/devtools/api/projects.py: `AGENT_CHOICES`.
const AGENT_CHOICES = ['delete', 'detach'];

const TOO_LONG = 'That name is too long.';
const DETAIL_MAX = 300;
// NUL and the C0 / C1 control characters: never part of a name, and never sent.
const CONTROL = /[\u0000-\u001f\u007f-\u009f]/g;
// Characters that draw nothing. They may sit INSIDE a name (an emoji sequence is joined with
// one); a name made of nothing else is an empty name.
const INVISIBLE = /[\s­​-‍⁠﻿]/g;

/** `args.key`, only when the page itself put it there. */
const own = (args, key) => (Object.hasOwn(args, key) ? args[key] : undefined);
// The server's own note, cut to a name's length and stripped of control characters.
const safeDecode = (v) => {
  let out = v;
  try { out = decodeURIComponent(v); } catch { /* sent plain */ }
  return out.replace(CONTROL, '').slice(0, NAME_MAX);
};

/** The one hosted request `args` asks for — `{ method, pathname, body? }` — or
 *  `{ refused }`, the sentence saying why there is none. */
function request(args) {
  const refused = { refused: NOT_A_CHANGE };
  if (!args || typeof args !== 'object') return refused;
  const [action, id, name] = [own(args, 'action'), own(args, 'id'), own(args, 'name')];
  if (!Number.isSafeInteger(id) || id < 1) return refused;
  if (action === 'activate') return { method: 'POST', pathname: `/api/devtools/workspaces/${id}/activate/`, body: {} };
  const pathname = `/api/devtools/projects/${id}/`;
  if (action === 'delete') {
    const agents = own(args, 'agents');
    if (agents === undefined) return { method: 'DELETE', pathname };
    return AGENT_CHOICES.includes(agents) ? { method: 'DELETE', pathname: `${pathname}?agents=${agents}` } : refused;
  }
  if (action !== 'rename' || typeof name !== 'string') return refused;
  const clean = name.replace(CONTROL, '').trim();
  if (!clean.replace(INVISIBLE, '')) return refused;
  // Counted as the server counts it: characters, not UTF-16 halves.
  if ([...clean].length > NAME_MAX) return { refused: TOO_LONG };
  return { method: 'PATCH', pathname, body: { name: clean } };
}

/** The server's refusal body, or null. */
async function refused(res) {
  try { return await res.json(); } catch { return null; } // not JSON
}

/** The server's own sentence for a refusal (ninja's `detail`), cut to a sentence's length,
 *  or one that says it refused. */
function sentence(body, status) {
  const said = body && typeof body === 'object' ? body.detail : null;
  if (typeof said !== 'string' || !said.trim()) return `Your Varic server did not make that change (HTTP ${status}).`;
  return said.length > DETAIL_MAX ? `${said.slice(0, DETAIL_MAX - 1)}…` : said;
}

const refusal = async (res) => sentence(await refused(res), res.status);

/** Register the channel. `cloud` is what lib/cloudview.js's `install` returned. */
function install(ctx, ipcMain, cloud) {
  const origin = hostedOrigin(ctx.apiUrl);
  const server = cloudgate.hosted(() => ctx.session.fromPartition(PARTITION), origin);

  // The request `args` asks for, or `{ refused }`. A chat sync or delete names the workspace
  // its chat was made under (lib/cloudchat.js); a share or copy, and the team's keys and model
  // server (lib/cloudkeys.js), are on the active one.
  async function asked(args) {
    const team = cloudkeys.isTeam(args);
    if (!team && !cloudchat.isChat(args)) return request(args);
    const change = team ? cloudkeys.ask(args) : cloudchat.ask(args);
    if (change.refused) return change;
    if (team) {
      // Only into the workspace the page drew, and only while it is still the active one.
      const ws = await cloud.read('workspace');
      if (!ws.data) return { refused: ws.error || SIGN_IN_FIRST };
      return ws.data.id === change.workspace ? change.build(change.workspace) : { refused: cloudkeys.SWITCHED };
    }
    if (change.workspace) return change.build(change.workspace);
    const ws = await cloud.read('workspace');
    return ws.data ? change.build(ws.data.id) : { refused: ws.error || SIGN_IN_FIRST };
  }

  async function write(args) {
    if (!origin) return { ok: false, error: NOT_HTTPS };
    if (!cloud.admitted()) return { ok: false, error: SIGN_IN_FIRST };
    const ask = await asked(args);
    if (ask.refused) return { ok: false, error: ask.refused };
    let res;
    try {
      res = await server.send(ask.method, ask.pathname, ask.body);
    } catch {
      return { ok: false, error: cloudgate.UNREACHABLE };
    }
    if (!res) return { ok: false, error: cloudgate.UNREACHABLE };
    if (res.ok) {
      // A first connect that chose the team's harness names it (devtools/harness/autopick.py).
      const said = res.headers && typeof res.headers.get === 'function' ? res.headers.get('x-varic-harness-set') : null;
      const told = said ? { harness_set: safeDecode(said) } : {};
      if (ask.pathname.endsWith('/activate/')) await cloud.changed(); // another workspace's pass and rows
      // A new pass carries it. The change landed whatever the re-mint does: never an error here.
      else if (cloudkeys.isTeam(args) && ask.changes !== false && !ask.pathname.includes('/checks/')) await cloud.teamMoved().catch(() => {});
      const answer = ask.answer || (ask.pathname.endsWith('/sync/') ? cloudchat.syncAnswer : ask.pathname.endsWith('/copy/') ? cloudchat.copyAnswer : null);
      if (!answer) return { ok: true, ...told };
      let body = null;
      try { body = await res.json(); } catch { /* not JSON */ }
      const data = answer(body);
      return data ? { ok: true, data, ...told } : { ok: false, error: `Your Varic server did not ${ask.answer ? 'answer as expected' : 'save the chat'}.` };
    }
    if (res.status === 409 && ask.method === 'DELETE' && !ask.pathname.includes('?')) return { ok: false, error: await refusal(res), agents: true };
    // A chat write's status rides along so the page can tell a chat gone already (404) or
    // refused for good from one to try again (5xx); a naming save's refused field, so the page
    // puts the sentence under that input. Never the body.
    if (res.status !== 401 && res.status !== 403) {
      const body = await refused(res);
      const field = cloudkeys.refusedField(args, body);
      return { ok: false, error: sentence(body, res.status), ...(cloudchat.isChat(args) && { status: res.status }), ...(field && { field }) };
    }
    // 401 and 403 are both how the server says "not signed in" — and 403 is also how it
    // refuses a change from someone who is (CSRF, a permission). So the server is asked
    // which: the list's own read (lib/cloudview.js `projects`) puts the sign-in page up when
    // the session has ended, and when it has not, the refusal is shown as it was said.
    await cloud.projects();
    return { ok: false, error: cloud.admitted() ? await refusal(res) : SIGN_IN_FIRST };
  }

  // The app's own page and nothing else: not the cloud view, a child, a frame, or another
  // site in the main window (lib/sender.js).
  const fromMain = fromAppPage(ctx);
  ipcMain.handle(CHANNEL, (event, args) => (fromMain(event) ? write(args) : { ok: false, error: 'Not allowed.' }));
}

module.exports = { install, request, CHANNEL };
