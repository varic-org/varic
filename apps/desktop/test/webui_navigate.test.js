// `navigateInApp` — what a `varic://` deep link actually does to the window.
//
// WHY THIS SUITE EXISTS. The GitHub callback bounce (docs/private/CONNECT_GITHUB_PLAN.md §6 slice 5)
// promises that when the app is brought forward by the link, the surface it lands on has
// RE-READ its state — the Integrations row must flip to connected without a manual reload.
// Nothing in the SPA subscribes to deep-link arrival; what makes the promise true is that
// this function performs a real document LOAD, so the whole app remounts and every surface
// fetches on mount. That is a load-bearing property with no other test on it: swap the
// loadURL for an in-page route push and the promise silently stops holding.
//
// AND THE OTHER HALF OF THE SAME RULE. A link that names a DESTINATION is arriving somewhere,
// so it refetches. A bare `varic://open` names none — it parses to '/' and means "bring the app
// up", which the caller has already done by showing and focusing the window. Reloading on top of
// that destroys the surface that STARTED the round trip: the create wizard is a plain useState
// (ProjectsPage.tsx), so a reload takes the modal, every field typed, the step index and the
// running connect poll — and drops the user on the app home, which is not where they were.
// Both halves are pinned below, and the destination half is pinned against a
// "we're already there" generalisation of the bare-open guard.
//
// Run: node --test  (from apps/desktop)

const test = require('node:test');
const assert = require('node:assert');

const { navigateInApp } = require('../lib/webui');

function ctxWith(current) {
  const loaded = [];
  return {
    loaded,
    ctx: {
      win: {
        isDestroyed: () => false,
        webContents: { getURL: () => current },
        loadURL: (u) => loaded.push(u),
      },
    },
  };
}

test('a deep link is a full page LOAD, which is what makes the surface refetch', () => {
  const { ctx, loaded } = ctxWith('http://localhost:5174/devtools?project_id=1&tab=chat');
  assert.equal(navigateInApp(ctx, '/devtools?project_id=1&tab=integrations&section=github'), true);
  assert.deepEqual(loaded, [
    'http://localhost:5174/devtools?project_id=1&tab=integrations&section=github',
  ]);
});

test('the destination is joined to the WINDOW\'s origin, so a link cannot redirect the app', () => {
  const { ctx, loaded } = ctxWith('http://127.0.0.1:8765/devtools');
  navigateInApp(ctx, '/devtools/projects?tab=integrations&section=github&twin=7');
  assert.equal(loaded[0], 'http://127.0.0.1:8765/devtools/projects?tab=integrations&section=github&twin=7');
});

test('nothing loaded yet answers false — the caller parks the link instead of losing it', () => {
  const { ctx, loaded } = ctxWith('');
  assert.equal(navigateInApp(ctx, '/devtools'), false);
  assert.equal(loaded.length, 0);
  // about:blank between boot steps is not a page either.
  const blank = ctxWith('about:blank');
  assert.equal(navigateInApp(blank.ctx, '/devtools'), false);
});

test('a bare open surfaces the window without reloading the page under it', () => {
  // `varic://open` with nothing usable parses to '/' (deeplink.js). The caller already did the
  // whole job — showWindow() shows and focuses — so navigating would only cost the user the
  // surface that started the trip. True, not false: false means "park this, there is no page
  // yet", which would fire the link again on the next load.
  const { ctx, loaded } = ctxWith('http://localhost:5174/devtools?project_id=1&tab=chat');
  assert.equal(navigateInApp(ctx, '/'), true);
  assert.deepEqual(loaded, []);
});

test('a bare open with nothing loaded yet still parks, exactly as any other link does', () => {
  // The cold-start path is untouched by the guard above: there is no surface to protect, and
  // the link must wait for the first page rather than being swallowed by an early `true`.
  const { ctx, loaded } = ctxWith('');
  assert.equal(navigateInApp(ctx, '/'), false);
  assert.deepEqual(loaded, []);
  const blank = ctxWith('about:blank');
  assert.equal(navigateInApp(blank.ctx, '/'), false);
  assert.deepEqual(blank.loaded, []);
});

test('a destination is a real load even when the window is already sitting on it', () => {
  // The guard is for "bring the app up", NOT for "we are already there". An arrival is what
  // makes the Integrations row re-read its grant, and it has to happen on the second press too.
  const here = 'http://127.0.0.1:8765/devtools/projects?tab=integrations&section=github&twin=7';
  const { ctx, loaded } = ctxWith(here);
  assert.equal(navigateInApp(ctx, '/devtools/projects?tab=integrations&section=github&twin=7'), true);
  assert.deepEqual(loaded, [here]);
});

test('a destroyed window answers false rather than throwing', () => {
  const ctx = { win: { isDestroyed: () => true } };
  assert.equal(navigateInApp(ctx, '/devtools'), false);
  assert.equal(navigateInApp({ win: null }, '/devtools'), false);
});
