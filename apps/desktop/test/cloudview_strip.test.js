// The update strip docked under the cloud view (lib/updatestrip.js): the view gives it the room
// at the bottom while it shows, and it is placed only while a signed-in cloud view is up — not
// under the sign-in gate, not once the view is taken away.
//
// Run: node --test test/cloudview_strip.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { HOSTED, PAGE, json, rig, tick } = require('./cloudview_kit');

function fakeStrip(height = 32) {
  const s = { placed: [], height: () => height, place: (win, refit) => { s.placed.push(win); s.refit = refit; } };
  return s;
}

test('a cloud project with the strip showing: the view stops HEIGHT short of the bottom', async () => {
  const strip = fakeStrip(32);
  const r = await rig({ hooks: { strip } });
  r.cloud.open(PAGE);
  await tick();
  const view = r.views.at(-1);
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 1200, height: 772 - 32 });
  assert.equal(strip.placed.at(-1), r.ctx.win);
  // The strip comes or goes later: it asks the view to lay itself out again.
  strip.height = () => 0;
  strip.refit();
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 1200, height: 772 });
});

test('no strip: the whole window', async () => {
  const r = await rig({ hooks: { strip: fakeStrip(0) } });
  r.cloud.open(PAGE);
  await tick();
  assert.deepEqual(r.views.at(-1).bounds, { x: 0, y: 0, width: 1200, height: 772 });
});

test('taken away, the strip goes with it', async () => {
  const strip = fakeStrip(32);
  const r = await rig({ hooks: { strip } });
  r.cloud.open(PAGE);
  await tick();
  r.cloud.dismiss();
  assert.equal(strip.placed.at(-1), null);
});

test('the warmed view is laid out for the strip it will have', async () => {
  const strip = fakeStrip(32);
  const r = await rig({ hooks: { strip } });
  r.cloud.warm();
  await new Promise((resolve) => setTimeout(resolve, 1100)); // WARM_DELAY_MS
  const view = r.views.at(-1);
  assert.ok(view, 'warmed');
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 1200, height: 772 - 32 });
});

test('under the team sign-in there is no update strip, and the sign-in has the whole window', async () => {
  const strip = fakeStrip(32);
  const r = await rig({ hooks: { strip } });
  r.cloud.open('/login');
  await tick();
  assert.ok(r.views.length > 0, 'the sign-in is up');
  assert.deepEqual(r.gates.at(-1), true, 'the sign-in strip is placed');
  assert.ok(strip.placed.every((w) => w === null), `placed on ${strip.placed}`);
  assert.deepEqual(r.views.at(-1).bounds, { x: 0, y: 0, width: 1200, height: 772 });
});

test('signing out puts the gate up and takes the strip away', async () => {
  const strip = fakeStrip(32);
  const r = await rig({ hooks: { strip } });
  r.cloud.open(PAGE);
  await tick();
  r.cloud.signOut();
  assert.equal(strip.placed.at(-1), null);
});

test("the first workspace's step has the shell's Back; adding another has its own Cancel", async () => {
  const r = await rig({ hooks: { strip: fakeStrip(32) } });
  r.cloud.open('/onboarding');
  await tick();
  assert.equal(r.gates.at(-1), 'back');
  const wc = r.views[0].webContents;
  wc.handlers['did-navigate-in-page']({}, `${HOSTED}/onboarding?mode=add`, true);
  assert.equal(r.gates.at(-1), false);
  wc.handlers['did-navigate-in-page']({}, `${HOSTED}/login`, true);
  assert.equal(r.gates.at(-1), true);
});

test('the sign-in strip is up on sign-in, sign-up and the code step, and gone once past them', async () => {
  for (const page of ['/signup?workspace=Acme', '/verify-email', '/verify-email/', '/login?next=%2Fdevtools']) {
    const strip = fakeStrip(32);
    const r = await rig({ hooks: { strip } });
    r.cloud.open(page);
    await tick();
    assert.equal(r.gates.at(-1), true, page);
    assert.equal(strip.placed.at(-1), null, page);
    const wc = r.views.at(-1).webContents;
    wc.handlers['did-navigate-in-page']({}, `${HOSTED}/verify-email`, true);
    assert.equal(r.gates.at(-1), true, `${page}, then the code`);
    wc.handlers['did-navigate-in-page']({}, `${HOSTED}/devtools`, true);
    assert.equal(r.gates.at(-1), false, `${page}, signed in`);
  }
  const r = await rig();
  r.cloud.open('/signups');
  await tick();
  assert.equal(r.gates.at(-1), false);
});

test('sign-up is loaded afresh, never routed to in the kept page', async () => {
  const r = await rig();
  r.cloud.open(PAGE);
  await tick();
  r.cloud.dismiss();
  r.cloud.open('/signup?workspace=Acme');
  await tick();
  assert.match(r.views.at(-1).webContents.loaded.at(-1), /\/signup\?workspace=Acme/);
});
