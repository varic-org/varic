// The update strip docked under the cloud view (lib/updatestrip.js): the view gives it the room
// at the bottom while it shows, and it is placed only while a signed-in cloud view is up — not
// under the sign-in gate, not once the view is taken away.
//
// Run: node --test test/cloudview_strip.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { PAGE, json, rig, tick } = require('./cloudview_kit');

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
  await new Promise((resolve) => setTimeout(resolve, 1100)); // WARM_DELAY_MS
  const view = r.views.at(-1);
  assert.ok(view, 'warmed');
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 1200, height: 772 - 32 });
});

test('under the sign-in gate there is no strip, and the gate has the whole window', async () => {
  const strip = fakeStrip(32);
  const r = await rig({ admitted: false, hooks: { strip } });
  r.jar.answer = async () => json(401, { detail: 'Unauthorized' });
  await r.cloud.enter();
  await tick();
  assert.ok(r.views.length > 0, 'the gate is up');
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
