// The workspace menu over a team page (lib/workspacemenu.js): the hosted page asks for it by a
// door the shell takes, the names stay on this computer's own page, and a choice there puts the
// right page in front.
//
// Run: node --test test/workspacemenu.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');

const workspacemenu = require('../lib/workspacemenu');
const { menuDoor } = require('../lib/cloudroutes');
const { fromAppPage } = require('../lib/sender');
const { HOSTED, LOCAL, PAGE, rig, asPage, event, tick, inSight } = require('./cloudview_kit');

const DOOR = `${HOSTED}/workspace-menu?x=90.4&y=6&w=200&h=28`;

async function up(over = {}) {
  let cloud = null;
  let menu = null;
  const r = await rig({
    appRoot: path.join(__dirname, '..'), ...over,
    hooks: { menu: { open: (at) => menu.open(at), close: () => menu.close(), warm: () => {} } },
  });
  cloud = r.cloud;
  menu = workspacemenu.install(r.ctx, r.ipcMain, { home: () => cloud.doorHome(), dismiss: () => cloud.dismiss(), focus: () => cloud.focus() });
  r.ctx.menuContents = menu.contents;
  r.cloud.open(PAGE);
  await tick();
  const hosted = r.views[0];
  const press = async () => {
    const e = event();
    hosted.webContents.handlers['will-navigate'](e, DOOR);
    const view = r.views[1];
    if (view) view.webContents.send = (...args) => { (view.told ||= []).push(args); };
    for (let i = 0; i < 5; i += 1) await tick();
    return { e, view };
  };
  return { ...r, hosted, press };
}

test('only the team page\'s own /workspace-menu is the door, and where the button is is numbers', () => {
  assert.deepEqual(menuDoor(HOSTED, DOOR), { x: 90, y: 6, w: 200, h: 28 });
  assert.deepEqual(menuDoor(HOSTED, `${HOSTED}/workspace-menu?x=-5&y=abc&w=1e99`), { x: 0, y: 0, w: 10000, h: 0 });
  for (const not of ['https://evil.com/workspace-menu?x=1', `${HOSTED}/workspace-menus`, `${HOSTED}/devtools`, 'x']) assert.equal(menuDoor(HOSTED, not), null);
});

test('pressed, this computer\'s own page is laid over the team page, and the team page is told nothing', async () => {
  const { ctx, hosted, press } = await up();
  const ran = hosted.webContents.ran.length;
  const { e, view } = await press();
  assert.equal(e.prevented, true);
  assert.deepEqual(view.webContents.loaded, [`${LOCAL}/workspace-menu`]);
  assert.equal(view.options.webPreferences.preload, path.join(ctx.appRoot, 'preload.js'));
  assert.equal(view.background, '#00000000');
  assert.equal(inSight(ctx.win).at(-1), view);
  assert.deepEqual(view.told.at(-1), ['workspace-menu', { x: 90, y: 6, w: 200, h: 28 }]);
  assert.equal(hosted.webContents.ran.length, ran);
  assert.equal(fromAppPage(ctx)(asPage(view.webContents)), true);
  assert.equal(fromAppPage(ctx)(asPage(hosted.webContents)), false);
});

test('closed with nothing chosen, the team page is in front with the keyboard', async () => {
  const { channels, hosted, press } = await up();
  const { view } = await press();
  const focused = hosted.webContents.focused;
  await channels['workspace-menu-done'](asPage(view.webContents), {});
  assert.equal(view.visible, false);
  assert.equal(hosted.visible, true);
  assert.equal(hosted.webContents.focused, focused + 1);
});

test('a page of this computer\'s is loaded first, then in front; an address is refused', async () => {
  const { ctx, channels, hosted, press } = await up();
  const { view } = await press();
  const done = (p) => channels['workspace-menu-done'](asPage(view.webContents), { path: p });
  await done('https://evil.com/');
  assert.deepEqual(ctx.win.webContents.loaded, []);
  assert.equal(hosted.visible, true);
  await done('/workspaces/new?from=cloud');
  assert.deepEqual(ctx.win.webContents.loaded, [`${LOCAL}/workspaces/new?from=cloud`]);
  assert.equal(hosted.visible, false);
});

test('the workspace already open here: its page as it was left', async () => {
  const { ctx, channels, hosted, press } = await up();
  const { view } = await press();
  await channels['workspace-menu-done'](asPage(view.webContents), { path: '/this-computer' });
  assert.equal(hosted.visible, false);
  assert.deepEqual(ctx.win.webContents.loaded, []);
});

test('the team page itself cannot answer for the menu', async () => {
  const { channels, hosted, press } = await up();
  await press();
  await channels['workspace-menu-done'](asPage(hosted.webContents), { path: '/this-computer' });
  assert.equal(hosted.visible, true);
});

test('taken away with the team page', async () => {
  const { cloud, press } = await up();
  const { view } = await press();
  cloud.dismiss();
  assert.equal(view.visible, false);
});

test('this computer\'s server not up: the button goes home', async () => {
  const { ctx, hosted, press } = await up();
  ctx.runtime = { baseUrl: null };
  await press();
  assert.equal(hosted.visible, false);
});
