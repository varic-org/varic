// Workspace settings › Branches & PRs, signed in to a Varic server: the hosted workspace's naming,
// read through lib/cloudread.js (`naming`) and saved / previewed through lib/cloudkeys.js
// (`team-naming-*`, sent by lib/cloudwrite.js). Never this computer's.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const cloudkeys = require('../lib/cloudkeys');
const cloudwrite = require('../lib/cloudwrite');
const { HOSTED, json, rig } = require('./cloudview_kit');

const WORKSPACES = [
  { id: 4, name: 'Other', status: 'active', is_active: false, role: 'owner' },
  { id: 7, name: 'Acme', status: 'active', is_active: true, role: 'member' },
];
const NAMING = {
  branch_template: 'feat/{ticket}-{slug}', pr_title_template: '{ticket}: {title}', commit_template: '',
  require_issue_key: true, issue_key_pattern: '[A-Z]+-\\d+', issue_key_required_in: ['branch', 'pr_title'],
  issue_tracker: 'jira', issue_tracker_scope: 'KAN', agents_create_issues: false,
};
const SAVED = { ...NAMING, issue_key_suggestion: {}, trackers: [{ id: 'jira', name: 'Jira', scope_label: 'project', scope_help: '', ops: ['read'] }],
  effective: { tracker: 'jira', scope: 'KAN', detected: true } };
const PREVIEW = { sample: { title: 't' }, defaults: { branch: 'runner/{type}/{slug}-{id}' }, variables: [], branch: { valid: true }, pr_title: { valid: true }, commit: { valid: true } };
const refused = { refused: cloudkeys.NOT_A_CHANGE };
const save = (over = {}) => ({ workspace_id: 7, action: 'team-naming-save', ...NAMING, ...over });
const built = (args) => cloudkeys.ask(args).build?.(cloudkeys.ask(args).workspace);

async function app() {
  const minted = [];
  const r = await rig({ hooks: { onChange: async () => { minted.push(1); } } });
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  minted.length = 0; // signing in minted one
  const calls = () => r.fetched.map(([url, opts]) => `${opts.method || 'GET'} ${url.slice(HOSTED.length)}`);
  return { ...r, minted, calls, write: (args) => r.channels['cloud-project-write'](r.page, args), read: (ask) => r.channels['cloud-read'](r.page, ask) };
}

function serve(jar, table) {
  jar.answer = async (url, opts = {}) => {
    const at = new URL(url);
    const body = table[`${opts.method || 'GET'} ${at.pathname}${at.search}`];
    if (body === undefined) return json(404, { detail: 'no' });
    return typeof body === 'function' ? body(opts) : json(200, body);
  };
}

test('a naming save is one PUT of every field to the drawn workspace; a preview one POST of the three templates', () => {
  const put = built(save());
  assert.deepEqual([put.method, put.pathname, put.body], ['PUT', '/api/devtools/workspaces/7/naming/', NAMING]);
  assert.equal(put.changes, false, 'the team pass carries no naming: no re-mint');
  const post = built({ workspace_id: 7, action: 'team-naming-preview', branch_template: 'a', pr_title_template: 'b', commit_template: '' });
  assert.deepEqual([post.method, post.pathname, post.body], ['POST', '/api/devtools/workspaces/7/naming/preview/',
    { branch_template: 'a', pr_title_template: 'b', commit_template: '' }]);
  assert.equal(post.changes, false);
});

test('a naming change of any other shape is refused', () => {
  const { branch_template: _b, ...missing } = save();
  for (const args of [
    missing,
    save({ trackers: [] }),
    save({ path: '/api/devtools/logout/' }),
    save({ require_issue_key: 'yes' }),
    save({ agents_create_issues: 1 }),
    save({ issue_key_required_in: ['branch', 'everywhere'] }),
    save({ issue_key_required_in: 'branch' }),
    save({ branch_template: 'a\nb' }),
    save({ issue_tracker: 7 }),
    save({ issue_tracker_scope: 'x'.repeat(5000) }),
    { ...save(), workspace_id: undefined },
    { workspace_id: 7, action: 'team-naming-preview', branch_template: 'a', pr_title_template: 'b' },
    { workspace_id: 7, action: 'team-naming-preview', branch_template: 'a', pr_title_template: 'b', commit_template: '', extra: 1 },
  ]) assert.deepEqual(cloudkeys.ask(args), refused, JSON.stringify(args));
});

test('the hosted naming is read on the active workspace, trackers and the person’s role there included', async () => {
  const { read, calls, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/workspaces/7/naming/': SAVED });
  assert.deepEqual(await read({ kind: 'naming' }), { signedIn: true, data: SAVED, workspace: { id: 7, name: 'Acme', role: 'member' } });
  assert.deepEqual(calls(), ['GET /api/devtools/workspaces/', 'GET /api/devtools/workspaces/7/naming/']);
  assert.deepEqual((await read({ kind: 'naming', id: '../x' })).signedIn, false, 'a read names no id');
});

test('save lands in the hosted workspace, answers the saved naming, mints nothing; another workspace is refused', async () => {
  const { write, calls, jar, minted, sent } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'PUT /api/devtools/workspaces/7/naming/': { ...SAVED, secret: 'x' } });
  assert.deepEqual(await write(save()), { ok: true, data: SAVED });
  assert.deepEqual(calls(), ['GET /api/devtools/workspaces/', 'GET /api/devtools/csrf/', 'PUT /api/devtools/workspaces/7/naming/']);
  assert.equal(minted.length, 0);
  assert.deepEqual(sent, []);
  assert.equal((await write(save({ workspace_id: 4 }))).error, cloudkeys.SWITCHED);
});

test('a refused field comes back named, so the page puts the sentence under that input', async () => {
  const { write, jar } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'PUT /api/devtools/workspaces/7/naming/': () => json(422, { detail: 'Connect it in Integrations first.', field: 'issue_tracker' }) });
  assert.deepEqual(await write(save()), { ok: false, error: 'Connect it in Integrations first.', field: 'issue_tracker' });
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'PUT /api/devtools/workspaces/7/naming/': () => json(422, { detail: 'No.', field: 'password' }) });
  assert.deepEqual(await write(save()), { ok: false, error: 'No.' }, 'only a naming field is named');
});

test('a preview answers the dry-run and changes nothing', async () => {
  const { write, jar, minted } = await app();
  serve(jar, { 'GET /api/devtools/workspaces/': WORKSPACES, 'GET /api/devtools/csrf/': {},
    'POST /api/devtools/workspaces/7/naming/preview/': PREVIEW });
  assert.deepEqual(await write({ workspace_id: 7, action: 'team-naming-preview', branch_template: 'a', pr_title_template: 'b', commit_template: '' }),
    { ok: true, data: PREVIEW });
  assert.equal(minted.length, 0);
});
