// The landing chat's text syncs to the hosted workspace through the shell (lib/cloudchat.js,
// sent by lib/cloudwrite.js): the page names an action and hands a body whose SHAPE is checked
// here; main builds the one request it is: a sync or delete on the workspace the chat was made
// under, a share or copy on the active hosted workspace.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const cloudchat = require('../lib/cloudchat');
const cloudwrite = require('../lib/cloudwrite');
const { json, rig } = require('./cloudview_kit');

const U1 = '0b5c3a9e-1d2f-4c6b-9a7e-2f1d3c4b5a6e';
const U2 = '9f8e7d6c-5b4a-4321-8fed-cba987654321';
const CLOUD = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const msg = (over = {}) => ({ client_id: U2, role: 'user', content: 'hello', model: 'some-model', created_at: '2026-10-19T10:00:00Z', attachments: [{ name: 'notes.txt' }], ...over });
const sync = (over = {}) => ({ action: 'chat-sync', workspace_id: 7, body: { client_id: U1, title: 'A chat', pinned: false, messages: [msg()], ...over } });
const del = { action: 'chat-delete', workspace_id: 7, cloud_id: CLOUD };
const NOT_A_CHANGE = 'That is not a change the app can make on your Varic server.';

test('each chat action is exactly one fixed request; a sync or delete names its workspace', () => {
  const build = (args) => cloudchat.ask(args).build(7);
  assert.deepEqual(build(sync()), { method: 'POST', pathname: '/api/devtools/workspaces/7/conversations/sync/', body: sync().body });
  assert.deepEqual(build(del), { method: 'DELETE', pathname: `/api/devtools/workspaces/7/conversations/${CLOUD}/` });
  assert.equal(cloudchat.ask(sync()).workspace, 7);
  assert.equal(cloudchat.ask(del).workspace, 7);
  assert.equal(cloudchat.ask({ action: 'chat-share', cloud_id: CLOUD, shared: true }).workspace, undefined, 'a share is on the active workspace');
  assert.ok(cloudchat.ask({ action: 'chat-sync', workspace_id: 7, body: { client_id: U1, messages: [] } }).build, 'a synced title and pin are left out');
  assert.deepEqual(build({ action: 'chat-share', cloud_id: CLOUD, shared: true }), { method: 'POST', pathname: `/api/devtools/workspaces/7/conversations/${CLOUD}/share/` });
  assert.deepEqual(build({ action: 'chat-share', cloud_id: CLOUD, shared: false }), { method: 'POST', pathname: `/api/devtools/workspaces/7/conversations/${CLOUD}/unshare/` });
  assert.deepEqual(build({ action: 'chat-copy', cloud_id: CLOUD }), { method: 'POST', pathname: `/api/devtools/workspaces/7/conversations/${CLOUD}/copy/`, body: {} });
});

// The model and the server take a 255-character title; a 201–255 one never synced.
test('a title up to 255 characters syncs; 256 is refused', () => {
  assert.ok(cloudchat.ask(sync({ title: 'x'.repeat(255) })).build);
  assert.deepEqual(cloudchat.ask(sync({ title: 'x'.repeat(256) })), { refused: NOT_A_CHANGE });
  // Counted in characters, as the server counts: 140 emoji are 280 UTF-16 units.
  assert.ok(cloudchat.ask(sync({ title: '\u{1F600}'.repeat(140) })).build);
  assert.deepEqual(cloudchat.ask(sync({ title: '\u{1F600}'.repeat(256) })), { refused: NOT_A_CHANGE });
});

// Review 5 + 7 + 10: a copy answers its id and title; a refusal carries the HTTP status, so the
// page can tell "gone already" (a delete's 404) and "will never pass" from "try again".
test('chat-copy answers the copy; a refusal carries its status', async () => {
  const r = await rig();
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  const ws = json(200, [{ id: 7, name: 'Acme', status: 'active', is_active: true }]);
  r.jar.answer = async (url, opts) => (new URL(url).pathname === '/api/devtools/workspaces/' ? ws : opts.method === 'POST' ? json(200, { id: CLOUD, title: 'Theirs', owner: 'SECRET', messages: [] }) : json(200, {}));
  assert.deepEqual(await r.channels['cloud-project-write'](r.page, { action: 'chat-copy', cloud_id: CLOUD }), { ok: true, data: { id: CLOUD, title: 'Theirs' } });
  r.jar.answer = async (url) => (new URL(url).pathname === '/api/devtools/workspaces/' ? json(200, [{ id: 7, status: 'active', is_active: true }]) : json(404, { detail: 'Conversation not found.' }));
  assert.deepEqual(await r.channels['cloud-project-write'](r.page, del), { ok: false, error: 'Conversation not found.', status: 404 });
});

test('a body that is not the sync shape is refused before anything is sent', () => {
  const refused = [
    sync({ project_id: 3 }), sync({ visibility: 'shared' }), sync({ client_id: 'not-a-uuid' }), sync({ client_id: 7 }),
    sync({ title: 7 }), sync({ pinned: 'yes' }), sync({ messages: 'hi' }),
    sync({ messages: [msg({ project_id: 3 })] }), sync({ messages: [msg({ client_id: 'x' })] }),
    sync({ messages: [msg({ role: 'system' })] }), sync({ messages: [msg({ content: 7 })] }),
    sync({ messages: [msg({ model: 'm'.repeat(201) })] }), sync({ messages: [msg({ created_at: 'yesterday' })] }),
    sync({ messages: [msg({ attachments: [{ name: 'a', bytes: 'AAAA' }] })] }), sync({ messages: [msg({ attachments: 'a' })] }),
    sync({ messages: Array.from({ length: 201 }, () => msg()) }),
    sync({ messages: [msg({ content: 'x'.repeat(1024 * 1024) })] }), sync({ messages: [msg({ content: 'x'.repeat(1_000_000) })] }),
    { action: 'chat-sync' }, { action: 'chat-sync', body: null }, { action: 'chat-sync', body: [] },
    { ...del, cloud_id: 3 }, { ...del, cloud_id: '../../logout' }, { action: 'chat-delete', workspace_id: 7 }, { action: 'chat-delete', cloud_id: CLOUD },
    { ...sync(), workspace_id: 0 }, { ...sync(), workspace_id: '7' }, { ...sync(), workspace_id: 7.5 }, { action: 'chat-sync', body: sync().body },
    { ...del, workspace_id: -1 }, { ...del, workspace_id: '7/../../x' },
    { action: 'chat-share', cloud_id: CLOUD }, { action: 'chat-share', cloud_id: CLOUD, shared: 'yes' },
    { action: 'chat-sync', ...sync(), extra: 1 }, { action: 'chat-rename', cloud_id: CLOUD },
    { action: 'chat-copy' }, { action: 'chat-copy', cloud_id: 3 }, { action: 'chat-copy', cloud_id: CLOUD, shared: true },
  ];
  for (const args of refused) assert.deepEqual(cloudchat.ask(args), { refused: NOT_A_CHANGE }, JSON.stringify(args).slice(0, 120));
  assert.ok(cloudchat.ask(sync({ messages: [] })).build, 'an empty chat syncs its title');
  assert.ok(cloudchat.ask(sync({ messages: [msg({ attachments: [] , model: '' })] })).build);
  const inherited = Object.assign(Object.create({ cloud_id: CLOUD }), { action: 'chat-delete' });
  assert.deepEqual(cloudchat.ask(inherited), { refused: NOT_A_CHANGE });
});

// Review: the outbox follows the workspace the app pushed; hosted may have switched to another
// by the time a chat is sent. The sync goes where the chat was made, never to the active one.
test('chat-sync: on the workspace the chat was made under, and only the id and the synced client ids come back', async () => {
  const r = await rig();
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  const posted = [];
  r.jar.answer = async (url, opts) => {
    const at = new URL(url).pathname;
    if (at === '/api/devtools/workspaces/') return json(200, [{ id: 9, name: 'Other', status: 'active', is_active: true }]);
    if (opts.method === 'POST') { posted.push([at, JSON.parse(opts.body)]); return json(200, { id: CLOUD, synced: [U2], owner: 'SECRET' }); }
    return json(200, {});
  };
  const res = await r.channels['cloud-project-write'](r.page, sync());
  assert.deepEqual(res, { ok: true, data: { id: CLOUD, synced: [U2] } });
  assert.deepEqual(posted, [['/api/devtools/workspaces/7/conversations/sync/', sync().body]]);
  assert.ok(!r.fetched.some(([url]) => new URL(url).pathname === '/api/devtools/workspaces/'), 'the active workspace is not asked');
  r.jar.answer = async (url, opts) => (opts.method === 'POST' ? json(200, { id: 'x', synced: 'all' }) : json(200, [{ id: 7, status: 'active', is_active: true }]));
  assert.equal((await r.channels['cloud-project-write'](r.page, sync())).ok, false, 'an answer of another shape is not a sync');
});

test('a chat write is refused without asking the server, and offline says so', async () => {
  const r = await rig();
  cloudwrite.install(r.ctx, r.ipcMain, r.cloud);
  assert.deepEqual(await r.channels['cloud-project-write'](r.page, sync({ project_id: 3 })), { ok: false, error: NOT_A_CHANGE });
  assert.equal(r.fetched.length, 0);
  r.jar.answer = async () => { throw new Error('net::ERR'); };
  assert.deepEqual(await r.channels['cloud-project-write'](r.page, del), { ok: false, error: 'Your Varic server could not be reached.' });
});
