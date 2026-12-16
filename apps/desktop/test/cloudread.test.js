// What the local page reads from the hosted server (lib/cloudread.js): fetched in main with
// the partition's cookies, and only the rows go back.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { HOSTED, rig } = require('./cloudview_kit');

test('cloudProjects asks the hosted server with the partition\'s cookies, and returns the rows alone', async () => {
  const { channels, fetched, jar, page } = await rig();
  const rows = [{ id: 41, name: 'storefront', workspace_id: 7 }, { id: 42, name: 'billing-api', workspace_id: 7 }];
  jar.answer = async (url) => ({ status: 200, ok: true, headers: { 'set-cookie': 'sessionid=SECRET' }, json: async () => (url.includes('/workspaces/') ? WORKSPACES : rows) });
  const res = await channels['cloud-projects'](page);
  assert.deepEqual(res, { signedIn: true, projects: rows });
  assert.ok(jar.partitions.every((x) => x === 'persist:varic-cloud'));
  assert.ok(fetched.some((f) => f[0] === `${HOSTED}/api/devtools/projects/`));
  assert.equal(fetched[0][1].credentials, 'include');
  assert.equal(fetched[0][1].redirect, 'error', 'a redirect off the server is not followed with the cookies');
  assert.ok(fetched[0][1].signal, 'bounded: eight seconds');
  assert.ok(!JSON.stringify(res).includes('SECRET'));
});

test('cloudProjects lists only the active workspace\'s projects (R620)', async () => {
  const { channels, jar, page } = await rig();
  const rows = [{ id: 1, workspace_id: 7 }, { id: 2, workspace_id: 4 }];
  serve(jar, { '/api/devtools/projects/': rows, '/api/devtools/workspaces/': WORKSPACES });
  assert.deepEqual((await channels['cloud-projects'](page)).projects, [rows[0]]);
  serve(jar, { '/api/devtools/projects/': rows, '/api/devtools/workspaces/': WORKSPACES.map((w) => ({ ...w, is_active: w.id === 4 })) });
  assert.deepEqual((await channels['cloud-projects'](page)).projects, [rows[1]]);
});

test('cloudProjects: unreachable, and a server that answers something else (signed out is the gate)', async () => {
  const { channels, jar, page, views } = await rig();
  jar.answer = async () => { throw new Error('net::ERR_CONNECTION_REFUSED at https://uat.varic.ai/?token=SECRET'); };
  assert.deepEqual(await channels['cloud-projects'](page), { signedIn: false, projects: [], error: 'Your Varic server could not be reached.' });
  // The front door up and the app behind it down (502) is unreachable too: offline rules apply.
  jar.answer = async () => ({ status: 502, ok: false, json: async () => { throw new Error('html'); } });
  assert.deepEqual(await channels['cloud-projects'](page), { signedIn: false, projects: [], error: 'Your Varic server could not be reached.' });
  jar.answer = async () => ({ status: 404, ok: false, json: async () => ({}) });
  assert.deepEqual(await channels['cloud-projects'](page), { signedIn: false, projects: [], error: 'Your Varic server did not list its projects (HTTP 404).' });
  jar.answer = async () => ({ status: 200, ok: true, json: async () => ({ results: 'not a list' }) });
  assert.equal((await channels['cloud-projects'](page)).signedIn, false);
  assert.equal(views.length, 0, 'none of these is "signed out": the app stays open');
});

// ── the hosted list is never shown ───────────────────────────────────────────

// ── cloudRead(kind): the page names a kind, never a path ─────────────────────

const WORKSPACES = [
  { id: 4, name: 'Other', slug: 'other', status: 'active', is_active: false, harness_name: null },
  { id: 7, name: 'Acme', slug: 'acme', status: 'active', is_active: true, harness_name: 'Claude Code', member_count: 3 },
  { id: 9, name: 'Invited', slug: 'inv', status: 'invited', is_active: false },
];

/** A hosted server answering by path; anything it was not told about is a 404. */
function serve(jar, table) {
  jar.answer = async (url) => {
    const at = new URL(url);
    const body = table[`${at.pathname}${at.search}`];
    if (body === undefined) return { status: 404, ok: false, json: async () => ({ detail: 'no' }) };
    if (typeof body === 'number') return { status: body, ok: false, json: async () => ({}) };
    return { status: 200, ok: true, headers: { 'set-cookie': 'sessionid=SECRET' }, json: async () => body };
  };
}

test('cloudRead refuses a kind it does not know, and asks the server nothing', async () => {
  const { channels, fetched, page } = await rig();
  for (const kind of ['', 'members', '/api/devtools/projects/', '__proto__', 'toString', undefined, null, 7, 'projects', { kind: { kind: 'projects' } }, { kind: 'toString' }]) {
    const res = await channels['cloud-read'](page, kind);
    assert.equal(res.signedIn, false, String(kind));
    assert.match(res.error, /not something the app reads/, String(kind));
  }
  assert.equal(fetched.length, 0);
});

test('cloudRead builds every path from its table, on the hosted origin', async () => {
  const { channels, fetched, jar, page } = await rig();
  serve(jar, {
    '/api/devtools/projects/': [{ id: 1 }],
    '/api/devtools/workspaces/': WORKSPACES,
    '/api/agents/?workspace_id=7': [{ id: 3, workspace_id: 7, name: 'triage' }],
    '/api/devtools/workspaces/7/ai-keys/': { providers: ['openai'], chatgpt_account: '' },
  });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'projects' }), { signedIn: true, rows: [{ id: 1 }] });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'agents' }), { signedIn: true, rows: [{ id: 3, workspace_id: 7, name: 'triage' }] });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'aiKeys' }), { signedIn: true, data: { providers: ['openai'], chatgpt_account: '' }, workspace: { id: 7, name: 'Acme' } });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'workspace' }), { signedIn: true, data: { id: 7, name: 'Acme', harness_name: 'Claude Code' } });
  for (const [url, opts] of fetched) {
    assert.equal(new URL(url).origin, HOSTED);
    assert.equal(opts.credentials, 'include');
    assert.equal(opts.redirect, 'error');
    assert.equal(opts.method, undefined, 'GET only');
  }
});

test('cloudRead: the active workspace is the one the server marks, never a first-joined guess', async () => {
  const { channels, fetched, jar, page } = await rig();
  serve(jar, { '/api/devtools/workspaces/': WORKSPACES, '/api/devtools/workspaces/7/ai-keys/': { providers: [] } });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'aiKeys' }), { signedIn: true, data: { providers: [] }, workspace: { id: 7, name: 'Acme' } });
  assert.equal(fetched.at(-1)[0], `${HOSTED}/api/devtools/workspaces/7/ai-keys/`);
  // The server marks its implicit pick (`list_workspaces`); a list marking none has none.
  serve(jar, { '/api/devtools/workspaces/': WORKSPACES.map((w) => ({ ...w, is_active: false })) });
  assert.match((await channels['cloud-read'](page, { kind: 'agents' })).error, /no workspace/i);
  serve(jar, { '/api/devtools/workspaces/': [WORKSPACES[2]] });
  const res = await channels['cloud-read'](page, { kind: 'agents' });
  assert.equal(res.signedIn, true);
  assert.match(res.error, /no workspace/i);
});

test('cloudRead workspaces: what the default harness runs (`harness_rev`) rides beside its id, for the pass', async () => {
  const { channels, jar, page } = await rig();
  serve(jar, { '/api/devtools/workspaces/': [{ ...WORKSPACES[1], harness_id: 'ours', harness_rev: 'abc123' }, WORKSPACES[0]] });
  assert.deepEqual((await channels['cloud-read'](page, { kind: 'workspaces' })).data,
    { active: { id: 7, name: 'Acme', harness: 'ours', rev: 'abc123' }, others: [{ id: 4, name: 'Other', harness: null }] });
});

test('cloudRead workspaces: the team’s GitHub as its pass lists it (`github_rev`) rides too, when the server says', async () => {
  const { channels, jar, page } = await rig();
  serve(jar, { '/api/devtools/workspaces/': [{ ...WORKSPACES[1], github_rev: 'g1' }, { ...WORKSPACES[0], github_rev: '' }] });
  assert.deepEqual((await channels['cloud-read'](page, { kind: 'workspaces' })).data,
    { active: { id: 7, name: 'Acme', harness: null, githubRev: 'g1' }, others: [{ id: 4, name: 'Other', harness: null, githubRev: '' }] });
});

test('cloudRead workspaces: the team’s databases as its pass lists them (`databases_rev`) ride too', async () => {
  const { channels, jar, page } = await rig();
  serve(jar, { '/api/devtools/workspaces/': [{ ...WORKSPACES[1], databases_rev: 'd1' }, WORKSPACES[0]] });
  assert.deepEqual((await channels['cloud-read'](page, { kind: 'workspaces' })).data,
    { active: { id: 7, name: 'Acme', harness: null, databasesRev: 'd1' }, others: [{ id: 4, name: 'Other', harness: null }] });
});

test('cloudRead workspaces: the active one and every other one the person is an active member of', async () => {
  const { channels, cloud, fetched, jar, page } = await rig();
  serve(jar, { '/api/devtools/workspaces/': WORKSPACES, '/api/devtools/workspaces/4/ai-keys/': { keys: [] } });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'workspaces' }),
    { signedIn: true, data: { active: { id: 7, name: 'Acme', harness: null }, others: [{ id: 4, name: 'Other', harness: null }] } });
  // Main alone reads another member workspace's (a pass per workspace); never an invited one.
  assert.deepEqual(await cloud.read('aiKeys', undefined, 4), { signedIn: true, data: { keys: [] }, workspace: { id: 4, name: 'Other' } });
  assert.equal(fetched.at(-1)[0], `${HOSTED}/api/devtools/workspaces/4/ai-keys/`);
  assert.match((await cloud.read('aiKeys', undefined, 9)).error, /no workspace/i);
});

test('cloudRead hands back no cookie or token, whatever the server sends', async () => {
  const { channels, jar, page } = await rig();
  serve(jar, { '/api/devtools/workspaces/': WORKSPACES, '/api/devtools/workspaces/7/ai-keys/': { providers: [] } });
  for (const kind of ['projects', 'agents', 'aiKeys', 'workspace']) {
    assert.ok(!JSON.stringify(await channels['cloud-read'](page, { kind })).includes('SECRET'), kind);
  }
});

test('cloudRead: a 401 is the gate; a workspace\'s 403 is a refusal, not a sign-out', async () => {
  const forbidden = await rig();
  serve(forbidden.jar, { '/api/devtools/workspaces/': WORKSPACES, '/api/devtools/workspaces/7/ai-keys/': 403 });
  const refused = await forbidden.channels['cloud-read'](forbidden.page, { kind: 'aiKeys' });
  assert.equal(refused.signedIn, false);
  assert.match(refused.error, /HTTP 403/);
  assert.equal(forbidden.cloud.admitted(), true);

  const { channels, jar, page, cloud, views } = await rig();
  serve(jar, { '/api/devtools/workspaces/': WORKSPACES, '/api/agents/?workspace_id=7': 401 });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'agents' }), { signedIn: false });
  assert.equal(cloud.admitted(), false);
  assert.match(views[0].webContents.loaded.at(-1), /\/login/);
});

test('cloudRead: unreachable, and not signed in yet', async () => {
  const { channels, jar, page } = await rig();
  jar.answer = async () => { throw new Error('net::ERR_CONNECTION_REFUSED'); };
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'workspace' }), { signedIn: false, error: 'Your Varic server could not be reached.' });
  const gated = await rig({ admitted: false });
  assert.deepEqual(await gated.channels['cloud-read'](gated.page, { kind: 'agents' }), { signedIn: false });
});

test('only the app\'s own page may read', async () => {
  const { channels, fetched } = await rig();
  const stranger = { sender: {}, senderFrame: { url: 'https://evil.com/' } };
  assert.deepEqual(await channels['cloud-read'](stranger, { kind: 'projects' }), { signedIn: false });
  assert.equal(fetched.length, 0);
});

// ── the landing chat's hosted copies ─────────────────────────────────────────

const CID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';

test('cloudRead conversations and messages, on the active workspace; messages needs a conversation id', async () => {
  const { channels, fetched, jar, page } = await rig();
  serve(jar, {
    '/api/devtools/workspaces/': WORKSPACES,
    '/api/devtools/workspaces/7/conversations/': [{ id: CID, title: 'A chat' }],
    [`/api/devtools/workspaces/7/conversations/${CID}/messages/`]: { messages: [{ id: 1, role: 'user', content: 'hi' }] },
  });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'conversations' }), { signedIn: true, rows: [{ id: CID, title: 'A chat' }] });
  assert.deepEqual(await channels['cloud-read'](page, { kind: 'messages', id: CID }), { signedIn: true, data: { messages: [{ id: 1, role: 'user', content: 'hi' }] } });
  const before = fetched.length;
  for (const id of [undefined, 3, '../../logout', `${CID}/../x`, { id: CID }]) {
    const res = await channels['cloud-read'](page, { kind: 'messages', id });
    assert.equal(res.signedIn, false, String(id));
    assert.match(res.error, /not something the app reads/);
  }
  assert.equal(fetched.length, before, 'nothing asked');
  const extra = await channels['cloud-read'](page, { kind: 'agents', id: CID });
  assert.match(extra.error, /not something the app reads/, 'only messages takes an id');
});
