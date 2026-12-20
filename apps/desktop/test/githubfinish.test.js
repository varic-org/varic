// Connect GitHub finished on the app's own sign-in (lib/githubfinish.js), against the hosted
// server's stand-in. What must hold: the answer goes to the configured server and nowhere else,
// nothing about it is logged, and a refusal says what to do.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { install, REASONS, FINISH_PATH } = require('../lib/githubfinish');
const { HOSTED, json, rig } = require('./cloudview_kit');

const ANSWER = { state: 'SIGNED-STATE-0123456789', code: 'ONE-TIME-CODE' };
const INSTALL = 'https://github.com/apps/varic/installations/select_target?state=s2';

async function app(reply) {
  const { cloud, jar, fetched } = await rig();
  jar.answer = async (url) => (url.endsWith(FINISH_PATH) ? reply() : json(200, {}));
  const seen = { opened: [], warned: [], logged: [], shown: 0, ran: [] };
  const finish = install({
    server: cloud.server,
    contents: () => ({ executeJavaScript: async (code) => { seen.ran.push(code); } }),
    openExternal: async (url) => { seen.opened.push(url); },
    showWindow: () => { seen.shown += 1; },
    warn: (message, detail) => { seen.warned.push([message, detail]); },
    log: ({ line }) => { seen.logged.push(line); },
  });
  const posts = () => fetched.filter(([url]) => url.endsWith(FINISH_PATH));
  return { finish, seen, posts };
}

test('done: posted to the server with its CSRF token, then the app comes forward and the page asks', async () => {
  const { finish, seen, posts } = await app(() => json(200, { status: 'done' }));
  await finish(ANSWER);
  const [[url, opts]] = posts();
  assert.equal(url, `${HOSTED}${FINISH_PATH}`);
  assert.equal(opts.method, 'POST');
  assert.equal(opts.headers['X-CSRFToken'], 'CSRF');
  assert.deepEqual(JSON.parse(opts.body), ANSWER);
  assert.equal(seen.shown, 1);
  assert.match(seen.ran[0], /varic-github-finished/);
  assert.deepEqual(seen.warned, []);
});

test('continue: GitHub\u2019s install page opens in the browser and the app stays behind it', async () => {
  const { finish, seen } = await app(() => json(200, { status: 'continue', url: INSTALL }));
  await finish(ANSWER);
  assert.deepEqual(seen.opened, [INSTALL]);
  assert.equal(seen.shown, 0);
});

test('a refusal says what to do, and the code and state are in no log line', async () => {
  for (const [reply, detail] of [
    [() => json(200, { status: 'refused', reason: 'not_the_initiator' }), REASONS.not_the_initiator],
    [() => json(200, { status: 'refused', reason: 'never_heard_of' }), 'Press Connect GitHub again.'],
    [() => json(401, {}), REASONS.signed_out],
    [() => json(500, {}), REASONS.unreachable],
    [() => { throw new Error(`ECONNREFUSED ${ANSWER.code}`); }, REASONS.unreachable],
  ]) {
    const { finish, seen } = await app(reply);
    await finish(ANSWER);
    assert.equal(seen.warned[0][1], detail);
    assert.equal(seen.shown, 1);
    assert.equal(/ONE-TIME|SIGNED/.test(seen.logged.join()), false);
  }
});

test('a link the server did not sign raises nothing: any web page can fire one', async () => {
  const { finish, seen } = await app(() => json(200, { status: 'refused', reason: 'bad_state' }));
  await finish(ANSWER);
  assert.deepEqual([seen.warned, seen.shown], [[], 0]);
});

test('the same answer twice is posted once; after an unreachable server it may be tried again', async () => {
  let up = true;
  const { finish, posts } = await app(() => (up ? json(200, { status: 'done' }) : json(502, {})));
  await Promise.all([finish(ANSWER), finish(ANSWER)]);
  assert.equal(posts().length, 1);
  up = false;
  const other = { ...ANSWER, state: 'ANOTHER-STATE-0123456789' };
  await finish(other);
  await finish(other);
  assert.equal(posts().length, 3);
});
