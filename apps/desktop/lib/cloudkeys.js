// The team's AI keys, model server and default harness, changed from the app's own page (Settings › AI providers and Harness,
// "Everyone in <workspace>"), sent by lib/cloudwrite.js on the ACTIVE hosted workspace. The page
// names an action and hands the fields; their shape is checked HERE and the request built from a
// fixed table, so no path, method or other field can ride along.
//
// A key or a server's token passes through: it is in the request body and nowhere else — never
// on disk, never in a log, never handed back. A Claude subscription is never a team key: it is
// one person's sign-in, kept on this computer only, so `subscription` is refused here.
//
// Electron-free like the rest of lib/.
const NOT_A_CHANGE = 'That is not a change the app can make on your Varic server.';
const SWITCHED = 'You switched workspaces, so nothing was changed. Check the AI providers shown now and try again.';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const PROVIDER = /^[a-z][a-z0-9_]{0,31}$/;
// NUL and the C0 / C1 control characters: never part of a key, an address or a model id.
const CONTROL = /[\u0000-\u001f\u007f-\u009f]/;
const SECRET_MAX = 4096;
const URL_MAX = 2048;
const MODEL_MAX = 200;
const HARNESS = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$/;

const own = (o, key) => (Object.hasOwn(o, key) ? o[key] : undefined);
const isObject = (o) => !!o && typeof o === 'object' && !Array.isArray(o);
const onlyKeys = (o, keys) => Object.keys(o).every((k) => keys.includes(k));
const text = (v, max, required = false) => typeof v === 'string' && v.length <= max && !CONTROL.test(v) && (!required || !!v.trim());
const ws = (id) => `/api/devtools/workspaces/${id}`;

const ACTIONS = ['team-key-save', 'team-key-remove', 'team-server-test', 'team-server-save', 'team-server-remove', 'team-server-stop',
  'team-harness-save', 'team-harness-clear'];

const isTeam = (args) => isObject(args) && ACTIONS.includes(own(args, 'action'));
const workspaceId = (v) => Number.isSafeInteger(v) && v >= 1;
// The page names the workspace whose rows it drew (`workspace_id`): a change lands there or nowhere.
const WITH = (keys) => ['action', 'workspace_id', ...keys];

/** The fields of a server connection, as the page typed them. */
function server(args, extra) {
  const [url, token, model] = [own(args, 'base_url'), own(args, 'token') ?? '', own(args, 'model') ?? ''];
  if (!text(url, URL_MAX) || !text(token, SECRET_MAX) || !text(model, MODEL_MAX)) return null;
  return { base_url: url, token, model, ...extra };
}

// What a run or a status may say back: the server's own non-secret fields, nothing else.
const pick = (keys) => (body) => (isObject(body) ? Object.fromEntries(keys.filter((k) => Object.hasOwn(body, k)).map((k) => [k, body[k]])) : null);
const STATUS = pick(['connected', 'host', 'models', 'embedding_models', 'tool_support', 'compat', 'token_set', 'checks']);
const RUN = pick(['run_id', 'state', 'seq', 'tested_model', 'requested_model', 'rows', 'error', 'verdict', 'blocking', 'unfinished',
  'unconfirmed', 'warnings', 'models', 'embedding_models', 'needs_model', 'requests', 'min_window', 'wire', 'queued_s', 'note']);
const HARNESS_SET = pick(['harness_id', 'harness_name']);
const STARTED = (body) => (isObject(body) && typeof body.run_id === 'string' && UUID.test(body.run_id) ? { run_id: body.run_id } : null);

/** `{ workspace, build(workspaceId) → { method, pathname, body?, answer? } }`, or `{ refused }`.
 *  `workspace`: the one the page drew. `answer` turns the server's body into what the page is given. */
function ask(args) {
  const got = asked(args);
  if (got.refused) return got;
  const workspace = own(args, 'workspace_id');
  return workspaceId(workspace) ? { ...got, workspace } : { refused: NOT_A_CHANGE };
}

function asked(args) {
  const refused = { refused: NOT_A_CHANGE };
  if (!isTeam(args)) return refused;
  const action = own(args, 'action');
  const provider = own(args, 'provider');
  if (action === 'team-key-save') {
    const key = own(args, 'key');
    if (!onlyKeys(args, WITH(['provider', 'key'])) || !PROVIDER.test(provider ?? '') || provider === 'subscription' || !text(key, SECRET_MAX, true)) return refused;
    return { build: (id) => ({ method: 'PUT', pathname: `${ws(id)}/ai-keys/`, body: { provider, key: key.trim() } }) };
  }
  if (action === 'team-key-remove') {
    if (!onlyKeys(args, WITH(['provider'])) || !PROVIDER.test(provider ?? '') || provider === 'subscription') return refused;
    return { build: (id) => ({ method: 'DELETE', pathname: `${ws(id)}/ai-keys/${provider}/` }) };
  }
  if (action === 'team-server-test') {
    const stored = own(args, 'stored') ?? false;
    const body = onlyKeys(args, WITH(['base_url', 'token', 'model', 'stored'])) && typeof stored === 'boolean' && server(args, { stored });
    return body ? { build: (id) => ({ method: 'POST', pathname: `${ws(id)}/endpoint/checks/`, body, answer: STARTED }) } : refused;
  }
  if (action === 'team-server-save') {
    const run = own(args, 'check_run_id') ?? '';
    const body = onlyKeys(args, WITH(['base_url', 'token', 'model', 'check_run_id'])) && (run === '' || UUID.test(run)) && server(args, { check_run_id: run });
    return body ? { build: (id) => ({ method: 'PUT', pathname: `${ws(id)}/endpoint/`, body, answer: STATUS }) } : refused;
  }
  // The team's default harness: the workspace's own field, any active member (as its keys).
  if (action === 'team-harness-save') {
    const harness = own(args, 'harness_id');
    if (!onlyKeys(args, WITH(['harness_id'])) || typeof harness !== 'string' || !HARNESS.test(harness)) return refused;
    return { build: (id) => ({ method: 'PATCH', pathname: `${ws(id)}/`, body: { harness_id: harness }, answer: HARNESS_SET }) };
  }
  if (action === 'team-harness-clear') {
    return onlyKeys(args, WITH([])) ? { build: (id) => ({ method: 'PATCH', pathname: `${ws(id)}/`, body: { harness_id: '' }, answer: HARNESS_SET }) } : refused;
  }
  if (action === 'team-server-remove') {
    return onlyKeys(args, WITH([])) ? { build: (id) => ({ method: 'DELETE', pathname: `${ws(id)}/endpoint/`, answer: STATUS }) } : refused;
  }
  const run = own(args, 'run_id');
  if (action === 'team-server-stop' && onlyKeys(args, WITH(['run_id'])) && typeof run === 'string' && UUID.test(run)) {
    return { build: () => ({ method: 'POST', pathname: `/api/devtools/endpoint/checks/${run}/cancel/`, body: {}, answer: RUN }) };
  }
  return refused;
}

module.exports = { ask, isTeam, NOT_A_CHANGE, SWITCHED };
