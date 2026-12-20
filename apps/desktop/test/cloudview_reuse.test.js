// ONE hosted view per window, kept: Skills, Integrations, Models, Boxes and Settings open in a
// page that is already running, routed in place, instead of a new view booting the hosted app
// from nothing (measured: 2–4 s of an empty content area on EVERY open). Warmed once signed in.
// The see-through create wizard is the exception: a view that has shown an opaque page keeps
// that colour behind a see-through one, so the wizard gets a view of its own.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const paint = require('../lib/cloudview-paint');
const { WARM_PATH, WARM_DELAY_MS } = require('../lib/cloudview');
const { HOSTED, fakeWin, json, rig, tick, inSight } = require('./cloudview_kit');

const LOOK = 'vt=dark&vp=iris';
const SKILLS = `/devtools?tab=skills&${LOOK}`;
const routed = (wc) => wc.ran.map((code) => (code.match(/history\.pushState\(null, '', (".*?")\)/) || [])[1]).filter(Boolean).map((j) => JSON.parse(j));
// The team page took the user back to this computer (the switcher): the view is taken away.
const handBack = async (view) => { view.webContents.handlers["did-navigate-in-page"]({}, `${HOSTED}/this-computer`, true); await tick(); await tick(); };

async function opened(over) {
  const r = await rig(over);
  await r.channels['open-cloud'](r.page, { path: SKILLS });
  return r;
}

test('taken away, the view is kept: hidden on the window, its page still running', async () => {
  const { ctx, views } = await opened();
  await handBack(views[0]);
  assert.deepEqual(inSight(ctx.win), []);
  assert.equal(views[0].visible, false);
  assert.equal(views[0].webContents.closed, 0);
});

test('a kept view is put on the window ONCE: taken off and put back, it never draws again', async () => {
  // Measured on Electron 33, macOS; still applied: Skills, Projects, Skills left a blank window for good.
  const { ctx, channels, page, views } = await opened();
  const moves = [];
  const { addChildView, removeChildView } = ctx.win.contentView;
  ctx.win.contentView.addChildView = (v) => { moves.push('add'); addChildView(v); };
  ctx.win.contentView.removeChildView = (v) => { moves.push('remove'); removeChildView(v); };
  for (const tab of ['integrations', 'skills', 'runner']) {
    await handBack(views[0]);
    assert.equal(views[0].visible, false, tab);
    await channels['open-cloud'](page, { path: `/devtools?tab=${tab}&${LOOK}` });
    assert.equal(views[0].visible, true, tab);
  }
  assert.deepEqual(moves, []);
  assert.deepEqual(ctx.win.children, [views[0]]);
});

test('the next hosted tab opens in the SAME view, routed in place: no new view, no load', async () => {
  const { ctx, channels, page, views, cloud } = await opened();
  await handBack(views[0]);
  for (const tab of ['integrations', 'models', 'runner', 'skills']) {
    assert.deepEqual(await channels['open-cloud'](page, { path: `/devtools?tab=${tab}&${LOOK}` }), { ok: true });
    assert.deepEqual(ctx.win.children, [views[0]], tab);
    assert.equal(views[0].visible, true, tab);
    await handBack(views[0]);
  }
  assert.equal(views.length, 1);
  assert.equal(views[0].webContents.loaded.length, 1, 'loaded once, ever');
  assert.deepEqual(routed(views[0].webContents), ['/devtools?tab=integrations', '/devtools?tab=models', '/devtools?tab=runner', '/devtools?tab=skills']);
  assert.equal(cloud.contents(), null);
});

test('routed in place, it is shown only once the route has rendered', async () => {
  const { channels, page, views } = await opened();
  await handBack(views[0]);
  let settle;
  views[0].webContents.answer = (code) => (/pushState/.test(code) ? new Promise((resolve) => { settle = resolve; }) : true);
  const asking = channels['open-cloud'](page, { path: `/devtools?tab=models&${LOOK}` });
  await tick();
  assert.equal(views[0].visible, false, 'the last page it showed is never on screen');
  settle(true);
  await asking;
  assert.equal(views[0].visible, true);
});

test('a page in another look is loaded, in the same view', async () => {
  const { channels, page, views } = await opened();
  await handBack(views[0]);
  await channels['open-cloud'](page, { path: '/devtools?tab=models&vt=light&vp=iris' });
  assert.equal(views.length, 1);
  assert.deepEqual(views[0].webContents.loaded.at(-1), `${HOSTED}/devtools?tab=models&vt=light&vp=iris`);
  assert.deepEqual(routed(views[0].webContents), []);
});

test('a kept view on a page that failed, or on the sign-in, is loaded rather than routed', async () => {
  for (const at of ['data:text/html,failed', `${HOSTED}/login`, '']) {
    const { channels, page, views } = await opened();
    await handBack(views[0]);
    views[0].webContents.url = at;
    await channels['open-cloud'](page, { path: `/devtools?tab=models&${LOOK}` });
    assert.equal(views.length, 1, at);
    assert.equal(views[0].webContents.loaded.length, 2, at);
    assert.deepEqual(routed(views[0].webContents), [], at);
  }
  const { channels, page, views } = await opened();
  views[0].webContents.handlers['did-fail-load']({}, -102, 'refused', `${HOSTED}/devtools?tab=skills`, true);
  await handBack(views[0]);
  await channels['open-cloud'](page, { path: `/devtools?tab=models&${LOOK}` });
  assert.deepEqual(routed(views[0].webContents), [], 'a load that failed is not a page to route');
});

test('the see-through create wizard never reuses a kept view: it gets its own, the old one ends', async () => {
  const { ctx, channels, page, views } = await opened();
  await handBack(views[0]);
  await channels['open-cloud'](page, { path: `/devtools/projects?new=1&${LOOK}` });
  await tick();
  assert.equal(views.length, 2);
  assert.equal(views[0].webContents.closed, 1);
  assert.deepEqual(ctx.win.children, [views[1]], 'the old one is taken off the window as it ends');
  assert.deepEqual(views[1].webContents.loaded, [`${HOSTED}/devtools/projects?new=1&${LOOK}`]);
  // …and a page after the wizard is loaded, never routed: its document is the wizard's alone.
  await handBack(views[1]);
  await channels['open-cloud'](page, { path: SKILLS });
  assert.equal(views.length, 2);
  assert.deepEqual(routed(views[1].webContents), []);
  assert.equal(views[1].webContents.loaded.length, 2);
});

test('signed in, ONE view is warmed hidden on the window, and the first open routes in it', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { ctx, channels, page, views, cloud } = await rig({ nativeTheme: { shouldUseDarkColors: true } });
  cloud.warm();
  await tick();
  assert.equal(views.length, 0, 'not while the local page is starting');
  t.mock.timers.tick(WARM_DELAY_MS);
  await tick(); await tick();
  assert.equal(views.length, 1);
  assert.deepEqual(ctx.win.children, [views[0]], 'on the window from its build: put there later, it never draws');
  assert.deepEqual(inSight(ctx.win), []);
  assert.equal(views[0].visible, false);
  assert.deepEqual(views[0].bounds, { x: 0, y: 0, width: 1200, height: 772 }, 'laid out at the window\'s size');
  const warm = new URL(views[0].webContents.loaded[0]);
  assert.equal(`${warm.pathname}${warm.search}`.startsWith(WARM_PATH), true);
  views[0].webContents.url = `${HOSTED}${WARM_PATH}`;
  assert.equal(warm.searchParams.get('vt'), paint.look(ctx).vt, 'in the local page\'s look');
  await channels['open-cloud'](page, { path: '/devtools?tab=integrations&vt=dark' });
  assert.equal(views.length, 1);
  assert.equal(views[0].webContents.loaded.length, 1);
  assert.deepEqual(routed(views[0].webContents), ['/devtools?tab=integrations']);
});

test('another workspace: the kept view loads again, it is never routed with the old one\'s data', async () => {
  const { cloud, channels, page, views } = await opened();
  await handBack(views[0]);
  cloud.stale();
  await channels['open-cloud'](page, { path: SKILLS });
  assert.equal(views.length, 1);
  assert.deepEqual(routed(views[0].webContents), []);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${SKILLS}`, `${HOSTED}${SKILLS}`]);
});

test('the kept view goes with its window; the next window gets its own', async () => {
  const { ctx, cloud, views } = await opened();
  await handBack(views[0]);
  ctx.win.handlers.closed();
  assert.equal(views[0].webContents.closed, 1);
  ctx.win = fakeWin();
  cloud.open(SKILLS);
  assert.equal(views.length, 2);
  assert.deepEqual(ctx.win.children, [views[1]]);
});

test('a kept view is never throttled while hidden: it is routed and rendered off screen', async () => {
  const { views } = await opened();
  assert.equal(views[0].options.webPreferences.backgroundThrottling, false);
});

test('taken away from the wizard, the kept view is warmed again; one that is ready is left alone', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { cloud, channels, page, views } = await rig({ nativeTheme: { shouldUseDarkColors: true } });
  await channels['open-cloud'](page, { path: '/devtools/projects?new=1&vt=dark' });
  await handBack(views[0]);
  t.mock.timers.tick(WARM_DELAY_MS);
  await tick(); await tick();
  assert.equal(views.length, 1);
  assert.deepEqual(views[0].webContents.loaded.map((u) => new URL(u).search), ['?new=1&vt=dark&vp=iris', '?tab=skills&vt=dark&vp=iris']);
  await tick();
  cloud.open('/devtools?tab=models&vt=dark');
  await handBack(views[0]);
  t.mock.timers.tick(WARM_DELAY_MS);
  await tick(); await tick();
  assert.equal(views[0].webContents.loaded.length, 2, 'routed, and not loaded again');
});

test('signed out, or no team server answering, nothing is warmed', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  for (const answer of [async () => json(401, {}), async () => { throw new Error('down'); }]) {
    const { views, cloud, jar } = await rig();
    jar.answer = answer;
    cloud.warm();
    t.mock.timers.tick(WARM_DELAY_MS);
    await tick(); await tick();
    assert.equal(views.length, 0);
  }
});
