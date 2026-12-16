// Which hosted paths the cloud view may show, and which hand back to the app's own page
// (lib/cloudroutes.js). The view itself is cloudview.test.js.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { cloudPath, isListRoute, localFor } = require('../lib/cloudroutes');
const { HOSTED } = require('./cloudview_kit');

test('openCloud takes a path on the hosted server and nothing else', async () => {
  const table = [
    ['/devtools?project_id=3', '/devtools?project_id=3'],
    ['/devtools?project_id=3&tab=chat#x', '/devtools?project_id=3&tab=chat#x'],
    ['/login?next=%2Fdevtools%3Fproject_id%3D3', '/login?next=%2Fdevtools%3Fproject_id%3D3'],
    ['/', '/'],
    ['/a/../devtools', '/devtools'],
    ['//evil.com/devtools', null],
    ['/\\evil.com', null],
    ['\\\\evil.com', null],
    ['/devtools//x', null],
    ['/login?next=//evil.com', null],
    ['https://evil.com/devtools', null],
    ['https://uat.varic.ai/devtools', null],
    ['http:/devtools', null],
    ['javascript:alert(1)', null],
    ['data:text/html,x', null],
    ['file:///etc/passwd', null],
    ['devtools', null],
    ['@evil.com/', null],
    ['/@evil.com', '/@evil.com'],
    ['/dev tools', null],
    ['/devtools\n', null],
    ['/devtools\t?x', null],
    [`/${'a'.repeat(2001)}`, null],
    ['', null], [null, null], [undefined, null], [7, null], [{ toString: () => '/devtools' }, null],
  ];
  for (const [raw, want] of table) assert.equal(cloudPath(raw), want, String(raw));
});

test('which urls are the hosted project list', async () => {
  const table = [
    ['https://uat.varic.ai/devtools/projects', true],
    ['https://uat.varic.ai/devtools/projects/', true],
    ['https://uat.varic.ai/devtools/projects?github=connected', true],
    ['https://uat.varic.ai/devtools/projects#x', true],
    ['https://uat.varic.ai/devtools/projects?new=1', false],
    ['https://uat.varic.ai/devtools?project_id=3', false],
    // The workspace shell (no project open) is the app's own page only at the gate, where a
    // hosted sign-in lands; signed in it is the cloud workspace's (below).
    ['https://uat.varic.ai/devtools', true],
    ['https://uat.varic.ai/devtools?tab=skills', true],
    ['https://uat.varic.ai/devtools/projects/3', false],
    ['https://uat.varic.ai/login?next=/devtools/projects', false],
    ['https://uat.varic.ai/', false],
    ['https://evil.com/devtools/projects', false],
    ['http://uat.varic.ai/devtools/projects', false],
    ['about:blank', false], ['', false], [null, false],
  ];
  for (const [url, want] of table) assert.equal(isListRoute(HOSTED, url), want, String(url));
  for (const [url, want] of table) {
    const home = /\/devtools(\?tab=skills)?$/.test(String(url));
    assert.equal(isListRoute(HOSTED, url, false), home ? false : want, `signed in: ${url}`);
  }
  assert.equal(isListRoute(null, 'https://uat.varic.ai/devtools/projects'), false);
});

// The workspace pages that mix team rows with this computer's are the app's own page: the
// local page lists both groups. A team row's detail, a team create form and the team harness
// are the hosted view's.
test('the mixed lists hand back to the app\'s own page, signed in too', () => {
  const table = [
    ['/devtools?tab=agents', '/devtools?tab=agents'],
    ['/devtools/?tab=agents', '/devtools?tab=agents'],
    ['/devtools?tab=settings', '/devtools?tab=settings'],
    ['/devtools?tab=settings&section=providers', '/devtools?tab=settings&section=providers'],
    // The landing chat runs on this computer (it may spend just-me keys): the app's own page,
    // with the hosted chat it names passed through.
    ['/devtools?tab=chat', '/devtools?tab=chat'],
    ['/devtools?tab=chat&conversation=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee', '/devtools?tab=chat&conversation=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'],
    ['/devtools?project_id=3&tab=chat', null],
    ['/devtools?tab=agents&agent=3', null],
    ['/devtools?tab=agents&new=team', null],
    ['/devtools?tab=agents&new=1', null],
    ['/devtools?tab=settings&section=providers&add=team', null],
    ['/devtools?tab=settings&section=intelligence', null],
    ['/devtools?tab=settings&section=members', null],
    // Branches & PRs is the app's own page too (it edits the hosted workspace through the shell),
    // but a hosted link to it is the hosted page's to show: the same workspace either way.
    ['/devtools?tab=settings&section=naming', null],
    ['/devtools?project_id=3&tab=agents', null],
    ['/devtools?project_id=3&tab=settings', null],
    ['/devtools?tab=skills', null],
    ['/devtools?tab=integrations', null],
    ['/devtools?tab=integrations&section=slack', null],
    ['/devtools?tab=integrations&section=slack-computer', '/devtools?tab=integrations&section=slack-computer'],
    ['/devtools?tab=runner', null],
  ];
  for (const [page, want] of table) assert.equal(localFor(HOSTED, `${HOSTED}${page}`, false), want, page);
  assert.equal(localFor(HOSTED, 'https://evil.com/devtools?tab=agents', false), null);
});

// The switcher lists workspace names only: there is no "This computer" to hand back to.
test('plane=local is nothing special any more', () => {
  assert.equal(localFor(HOSTED, 'https://uat.varic.ai/devtools?plane=local', false), null);
  assert.equal(localFor(HOSTED, 'https://uat.varic.ai/devtools?plane=local'), '/devtools?plane=local');
});
