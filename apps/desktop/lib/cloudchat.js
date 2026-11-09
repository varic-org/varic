// The landing chat's writes to the hosted workspace (sent by lib/cloudwrite.js). On the desktop
// the workspace AI Chat runs on this computer; its TEXT is saved to the hosted workspace,
// private to its author. The page names an action and hands the body; its shape is checked
// HERE — strings, lengths, uuids, no key that is not listed — and the request is built from a
// fixed table. A sync or delete goes to the workspace the chat was made under (`workspace_id`,
// from the local outbox's row): the hosted session may have another one active by the time it
// is sent, and the server's membership check decides. Share and copy act on the ACTIVE hosted
// workspace. No project id or folder can ride along, and no visibility: only `chat-share`
// changes that. `chat-copy` makes a shared chat the caller's own.
//
// Electron-free like the rest of lib/.
const NOT_A_CHANGE = 'That is not a change the app can make on your Varic server.';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$/;
const MAX_MESSAGES = 200;
// One number on all three planes: the page's MAX_SYNC_BYTES and the server's MAX_BYTES (tests pin it).
const MAX_BYTES = 1_000_000;
const MAX_ATTACHMENTS = 20;
// services/backend/devtools/models/conversations/conversation.py: `title` is 255 characters.
const TITLE_MAX = 255;
const ROLES = ['user', 'assistant'];

const own = (o, key) => (Object.hasOwn(o, key) ? o[key] : undefined);
const isObject = (o) => !!o && typeof o === 'object' && !Array.isArray(o);
const onlyKeys = (o, keys) => isObject(o) && Object.keys(o).every((k) => keys.includes(k));
// Characters as the server counts them (code points), not UTF-16 units: an emoji is one.
const str = (v, max) => typeof v === 'string' && (v.length <= max || [...v].length <= max);
const uuid = (v) => typeof v === 'string' && UUID.test(v);
const workspaceId = (v) => Number.isSafeInteger(v) && v >= 1;

function message(m) {
  if (!onlyKeys(m, ['client_id', 'role', 'content', 'model', 'created_at', 'attachments'])) return false;
  const files = own(m, 'attachments') ?? [];
  return uuid(own(m, 'client_id')) && ROLES.includes(own(m, 'role')) && typeof own(m, 'content') === 'string'
    && str(own(m, 'model') ?? '', 200) && str(own(m, 'created_at'), 40) && ISO.test(own(m, 'created_at'))
    && Array.isArray(files) && files.length <= MAX_ATTACHMENTS
    && files.every((f) => onlyKeys(f, ['name']) && str(own(f, 'name'), 255));
}

function syncBody(b) {
  if (!onlyKeys(b, ['client_id', 'title', 'pinned', 'messages'])) return false;
  const messages = own(b, 'messages');
  return uuid(own(b, 'client_id')) && str(own(b, 'title') ?? '', TITLE_MAX) && typeof (own(b, 'pinned') ?? false) === 'boolean'
    && Array.isArray(messages) && messages.length <= MAX_MESSAGES && messages.every(message)
    && Buffer.byteLength(JSON.stringify(b)) <= MAX_BYTES;
}

/** `{ build(workspaceId) → { method, pathname, body? } }`, or `{ refused }` with the sentence.
 *  A sync or delete names its `workspace`; share and copy leave it to the caller (the active one). */
function ask(args) {
  const refused = { refused: NOT_A_CHANGE };
  if (!isObject(args)) return refused;
  const action = own(args, 'action');
  const base = (ws) => `/api/devtools/workspaces/${ws}/conversations/`;
  const workspace = own(args, 'workspace_id');
  if (action === 'chat-sync') {
    const body = own(args, 'body');
    if (!onlyKeys(args, ['action', 'workspace_id', 'body']) || !workspaceId(workspace) || !syncBody(body)) return refused;
    return { workspace, build: (ws) => ({ method: 'POST', pathname: `${base(ws)}sync/`, body }) };
  }
  const id = own(args, 'cloud_id');
  if (action === 'chat-delete' && onlyKeys(args, ['action', 'workspace_id', 'cloud_id']) && workspaceId(workspace) && uuid(id)) {
    return { workspace, build: (ws) => ({ method: 'DELETE', pathname: `${base(ws)}${id}/` }) };
  }
  const shared = own(args, 'shared');
  if (action === 'chat-share' && onlyKeys(args, ['action', 'cloud_id', 'shared']) && uuid(id) && typeof shared === 'boolean') {
    return { build: (ws) => ({ method: 'POST', pathname: `${base(ws)}${id}/${shared ? 'share' : 'unshare'}/` }) };
  }
  // A teammate's shared chat, copied on hosted as the caller's own: how it is carried on here.
  if (action === 'chat-copy' && onlyKeys(args, ['action', 'cloud_id']) && uuid(id)) {
    return { build: (ws) => ({ method: 'POST', pathname: `${base(ws)}${id}/copy/`, body: {} }) };
  }
  return refused;
}

/** What a sync answers the page: the hosted conversation's id and the client ids it holds. */
function syncAnswer(body) {
  if (!isObject(body) || !uuid(body.id) || !Array.isArray(body.synced) || !body.synced.every(uuid)) return null;
  return { id: body.id, synced: body.synced };
}

/** What a copy answers the page: the new chat's id and title, nothing else of it. */
function copyAnswer(body) {
  if (!isObject(body) || !uuid(body.id)) return null;
  return { id: body.id, title: typeof body.title === 'string' ? body.title.slice(0, TITLE_MAX) : '' };
}

const isChat = (args) => isObject(args) && String(own(args, 'action')).startsWith('chat-');

module.exports = { ask, syncAnswer, copyAnswer, isChat, NOT_A_CHANGE, MAX_BYTES };
