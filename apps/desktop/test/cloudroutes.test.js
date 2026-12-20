// Which hosted paths the team page may show, and its door back to this computer's page
// (lib/cloudroutes.js). The view itself is cloudview.test.js.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { cloudPath, isPersonalDoor } = require('../lib/cloudroutes');
const { HOSTED } = require('./cloudview_kit');

test('openCloud takes a path on the hosted server and nothing else', async () => {
  // The longest name, percent-encoded, inside a `next`.
  const LONGEST = `/login?next=${encodeURIComponent(`/onboarding?mode=create&name=${encodeURIComponent('🦊'.repeat(120))}`)}`;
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
    ['/signup?workspace=Acme%20%26%20Sons%2F%2F', '/signup?workspace=Acme%20%26%20Sons%2F%2F'],
    ['/signup?workspace=a//evil.com', null],
    [LONGEST, LONGEST],
    [`/${'a'.repeat(4001)}`, null],
    ['', null], [null, null], [undefined, null], [7, null], [{ toString: () => '/devtools' }, null],
  ];
  for (const [raw, want] of table) assert.equal(cloudPath(raw), want, String(raw));
});

// The team page's one door back to this computer's own page.
test('only /this-computer on the team server is the door back', () => {
  const table = [
    [`${HOSTED}/this-computer`, true],
    [`${HOSTED}/this-computer/`, true],
    [`${HOSTED}/this-computer?x=1`, true],
    [`${HOSTED}/devtools`, false],
    [`${HOSTED}/this-computer-not`, false],
    ['https://evil.com/this-computer', false],
    ['about:blank', false], ['', false], [null, false],
  ];
  for (const [url, want] of table) assert.equal(isPersonalDoor(HOSTED, url), want, String(url));
  assert.equal(isPersonalDoor(null, `${HOSTED}/this-computer`), false);
});
