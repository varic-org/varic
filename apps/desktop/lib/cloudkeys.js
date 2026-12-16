// The team's AI keys, model server, harnesses, default harness and naming (Branches & PRs), changed from the app's own page (Settings › AI providers and Harness,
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
const SWITCHED = 'You switched workspaces, so nothing was changed. Check what it shows now and try again.';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const PROVIDER = /^[a-z][a-z0-9_]{0,31}$/;
// NUL and the C0 / C1 control characters: never part of a key, an address or a model id.
const CONTROL = /[\u0000-\u001f\u007f-\u009f]/;
const SECRET_MAX = 4096;
const URL_MAX = 2048;
const MODEL_MAX = 200;
const HARNESS = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$/;
// A team harness's id, as the server mints it; its fields as devtools/schemas/harnesses.py holds them.
const TEAM_HARNESS = /^[0-9a-f]{32}$/;
const [NAME_MAX, DESCRIPTION_MAX, MODEL_ID_MAX] = [100, 500, 100];
// A reasoning effort as the catalog names one ('' for none).
const EFFORT = /^[a-z]{0,16}$/;
// devtools/harness/resolve.py `AGENT_MODEL_PERSONAS`.
const PERSONAS = ['sherlock', 'bughunter', 'architect', 'auditor'];
// devtools/schemas/projects.py `WorkspaceNamingIn`: every field, each of its own shape. Lengths
// are bounds, not the rule: the server says which field is too long, under that field.
const NAMING_TEXT = ['branch_template', 'pr_title_template', 'commit_template', 'issue_key_pattern', 'issue_tracker', 'issue_tracker_scope'];
const NAMING_FIELDS = [...NAMING_TEXT, 'require_issue_key', 'agents_create_issues', 'issue_key_required_in'];
const TEMPLATES = ['branch_template', 'pr_title_template', 'commit_template'];
const NAMING_MAX = 1000;
const PLACES = ['branch', 'pr_title', 'commits'];
const HARNESS_FIELDS = ['name', 'description', 'worker_model', 'review_model', 'worker_effort', 'review_effort', 'premap_enabled',
  'arch_review_enabled', 'agent_models'];

const own = (o, key) => (Object.hasOwn(o, key) ? o[key] : undefined);
const isObject = (o) => !!o && typeof o === 'object' && !Array.isArray(o);
const onlyKeys = (o, keys) => Object.keys(o).every((k) => keys.includes(k));
const text = (v, max, required = false) => typeof v === 'string' && v.length <= max && !CONTROL.test(v) && (!required || !!v.trim());
const ws = (id) => `/api/devtools/workspaces/${id}`;

const ACTIONS = ['team-key-save', 'team-key-remove', 'team-key-check', 'team-server-test', 'team-server-save', 'team-server-remove', 'team-server-stop',
  'team-harness-save', 'team-harness-clear', 'team-harness-create', 'team-harness-update', 'team-harness-delete',
  'team-naming-save', 'team-naming-preview'];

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

const modelId = (v) => text(v, MODEL_ID_MAX, true) && !/\s/.test(v);

/** A team harness as the page drew it: every field, each of its own shape, or null. */
function harness(args) {
  const f = Object.fromEntries(HARNESS_FIELDS.map((k) => [k, own(args, k)]));
  const agents = f.agent_models;
  // A description may run over lines; nothing else holds a control character.
  const described = typeof f.description === 'string' && text(f.description.replace(/[\n\t]/g, ' '), DESCRIPTION_MAX);
  if (!text(f.name, NAME_MAX, true) || !described || !modelId(f.worker_model) || !modelId(f.review_model)) return null;
  if (![f.worker_effort, f.review_effort].every((e) => typeof e === 'string' && EFFORT.test(e))) return null;
  if (typeof f.premap_enabled !== 'boolean' || typeof f.arch_review_enabled !== 'boolean') return null;
  if (!isObject(agents) || !onlyKeys(agents, PERSONAS) || !Object.values(agents).every(modelId)) return null;
  return { ...f, name: f.name.trim(), agent_models: Object.fromEntries(PERSONAS.filter((k) => Object.hasOwn(agents, k)).map((k) => [k, agents[k]])) };
}

/** The workspace's naming as the page drew it: every field, nothing else, or null. */
function naming(args, fields) {
  const f = Object.fromEntries(fields.map((k) => [k, own(args, k)]));
  if (!fields.filter((k) => NAMING_TEXT.includes(k)).every((k) => text(f[k], NAMING_MAX))) return null;
  if (fields === TEMPLATES) return f;
  if (typeof f.require_issue_key !== 'boolean' || typeof f.agents_create_issues !== 'boolean') return null;
  return Array.isArray(f.issue_key_required_in) && f.issue_key_required_in.every((p) => PLACES.includes(p)) ? f : null;
}

// What a run or a status may say back: the server's own non-secret fields, nothing else.
const pick = (keys) => (body) => (isObject(body) ? Object.fromEntries(keys.filter((k) => Object.hasOwn(body, k)).map((k) => [k, body[k]])) : null);
const STATUS = pick(['connected', 'host', 'models', 'embedding_models', 'tool_support', 'compat', 'token_set', 'checks']);
const RUN = pick(['run_id', 'state', 'seq', 'tested_model', 'requested_model', 'rows', 'error', 'verdict', 'blocking', 'unfinished',
  'unconfirmed', 'warnings', 'models', 'embedding_models', 'needs_model', 'requests', 'min_window', 'wire', 'queued_s', 'note']);
const HARNESS_SET = pick(['harness_id', 'harness_name']);
const ROW = pick(['id', 'team', 'is_builtin', ...HARNESS_FIELDS]);
/** A harness row the server answered, when it is a team's: nothing else is handed to the page. */
const teamRow = (body) => { const row = ROW(body); return row && TEAM_HARNESS.test(row.id ?? '') && row.team === true ? row : null; };
const teamRows = (body) => (isObject(body) && Array.isArray(body.harnesses) ? { harnesses: body.harnesses.map(teamRow).filter(Boolean) } : null);
// What the vendor said of a stored key: `ok` null when it could not be asked.
const VERDICT = (body) => (isObject(body) && [true, false, null].includes(own(body, 'ok')) ? pick(['ok', 'at', 'error'])(body) : null);
const NAMED = pick([...NAMING_FIELDS, 'issue_key_suggestion', 'trackers', 'effective']);
const PREVIEWED = pick(['sample', 'defaults', 'variables', 'branch', 'pr_title', 'commit']);
const DONE = (body) => (isObject(body) && body.ok === true ? { ok: true } : null);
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
  // Asks the vendor whether the team's stored key works; `changes: false`, nothing a pass carries moves.
  if (action === 'team-key-check') {
    if (!onlyKeys(args, WITH(['provider'])) || !PROVIDER.test(provider ?? '') || provider === 'subscription') return refused;
    return { build: (id) => ({ method: 'POST', pathname: `${ws(id)}/ai-keys/${provider}/check/`, body: {}, answer: VERDICT, changes: false }) };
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
  // A team harness: made, changed or deleted in the drawn workspace (the query names it, so the
  // server refuses a row of any other), by any active member.
  const made = own(args, 'harness_id');
  if (action === 'team-harness-create') {
    const body = onlyKeys(args, WITH(HARNESS_FIELDS)) && harness(args);
    return body ? { build: (id) => ({ method: 'POST', pathname: '/api/devtools/harnesses/', body: { ...body, workspace_id: id }, answer: teamRow }) } : refused;
  }
  if (action === 'team-harness-update') {
    const body = onlyKeys(args, WITH(['harness_id', ...HARNESS_FIELDS])) && TEAM_HARNESS.test(made ?? '') && harness(args);
    return body ? { build: (id) => ({ method: 'PUT', pathname: `/api/devtools/harnesses/${made}/?workspace_id=${id}`, body, answer: teamRow }) } : refused;
  }
  if (action === 'team-harness-delete') {
    if (!onlyKeys(args, WITH(['harness_id'])) || !TEAM_HARNESS.test(made ?? '')) return refused;
    return { build: (id) => ({ method: 'DELETE', pathname: `/api/devtools/harnesses/${made}/?workspace_id=${id}`, answer: DONE }) };
  }
  // Admins only (devtools/api/naming.py). The team pass carries no naming: nothing to mint again.
  if (action === 'team-naming-save') {
    const body = onlyKeys(args, WITH(NAMING_FIELDS)) && naming(args, NAMING_FIELDS);
    return body ? { build: (id) => ({ method: 'PUT', pathname: `${ws(id)}/naming/`, body, answer: NAMED, changes: false }) } : refused;
  }
  if (action === 'team-naming-preview') {
    const body = onlyKeys(args, WITH(TEMPLATES)) && naming(args, TEMPLATES);
    return body ? { build: (id) => ({ method: 'POST', pathname: `${ws(id)}/naming/preview/`, body, answer: PREVIEWED, changes: false }) } : refused;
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

/** The naming field a refused save names (a 422's `field`), so the page shows it under that input. */
const refusedField = (args, body) => (isObject(args) && own(args, 'action') === 'team-naming-save' && isObject(body)
  && NAMING_FIELDS.includes(body.field) ? body.field : null);

module.exports = { ask, isTeam, teamRows, refusedField, NOT_A_CHANGE, SWITCHED };
