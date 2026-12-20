// The version block (lib/versiongate.js): which app and server versions may work together, and
// the shell page that says why they may not. Its place over the window is lib/serverchoose.js's
// (test/serverchoose_block.test.js).
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const gate = require('../lib/versiongate');
const { ASK } = require('../lib/serverchoose');

const facts = (version, min_app_version) => ({ version, min_app_version });

test('core: major and minor of a release, or null for anything release.py would not accept', () => {
  assert.deepEqual(gate.core('0.2.47'), [0, 2]);
  assert.deepEqual(gate.core('1.3'), [1, 3]);
  assert.deepEqual(gate.core('0.3.0-rc.1+build.5'), [0, 3]);
  for (const bad of ['v0.2.47', '0.2.x', '', null, undefined, 'latest', '0', ' 0.2.1 x']) assert.equal(gate.core(bad), null, String(bad));
});

test('verdict: only major.minor counts; older than the floor or newer than the server blocks', () => {
  const rows = [
    ['0.2.47', facts('0.2.47', '0.2.0'), 'ok'],
    ['0.2.50', facts('0.2.47', '0.2.0'), 'ok'], // patch ahead
    ['0.2.1', facts('0.2.47', '0.2.0'), 'ok'], // patch behind
    ['0.3.0', facts('0.2.47', '0.2.0'), 'newer'],
    ['1.0.0', facts('0.9.3', '0.9.0'), 'newer'],
    ['0.1.99', facts('0.2.47', '0.2.0'), 'older'],
    ['0.9.0', facts('1.0.2', '1.0.0'), 'older'],
    ['0.3.0-rc.1', facts('0.3.4', '0.3.0'), 'ok'],
    ['0.2.47', facts('0.2.47', null), 'ok'],
    ['0.2.47', facts(null, '0.2.0'), 'ok'],
    ['0.2.47', facts('v0.3.0', '0.3.0'), 'ok'],
    ['0.2.47', facts('0.3.0', 'v0.3.0'), 'ok'],
    ['nonsense', facts('0.3.0', '0.3.0'), 'ok'],
    ['0.1.0', { offline: true }, 'ok'],
    ['0.1.0', {}, 'ok'],
    ['0.1.0', null, 'ok'],
    // A server whose own facts disagree (its floor above itself) is unknown, not a block for all.
    ['0.3.0', facts('0.3.0', '0.4.0'), 'ok'],
    ['0.1.0', facts('0.3.0', '0.4.0'), 'ok'],
    // A pre-release app (an rc tried against uat or prod) is never too new; too old still holds.
    ['0.3.0-rc.1', facts('0.2.47', '0.2.0'), 'ok'],
    ['1.0.0-beta+7', facts('0.9.3', '0.9.0'), 'ok'],
    ['0.1.0-rc.1', facts('0.2.47', '0.2.0'), 'older'],
  ];
  for (const [app, f, want] of rows) assert.equal(gate.verdict(app, f), want, `${app} on ${JSON.stringify(f)}`);
});

test('inconsistent: a server that names a floor above its own version', () => {
  assert.equal(gate.inconsistent(facts('0.3.0', '0.4.0')), true);
  assert.equal(gate.inconsistent(facts('0.3.5', '0.3.0')), false);
  assert.equal(gate.inconsistent(facts(null, '0.4.0')), false);
  assert.equal(gate.inconsistent({ offline: true }), false);
});

const base = { ask: ASK, dark: false, palette: null, name: 'varic.acme.com', host: 'varic.acme.com', origin: 'https://varic.acme.com', appVersion: '0.2.47', serverVersion: '0.3.1', minAppVersion: '0.3.0', canDownload: true, locked: false };
const page = (over) => decodeURIComponent(gate.blockUrl({ ...base, ...over }).split(',')[1]);
const buttons = (html) => [...html.matchAll(/<button[^>]*>([^<]*)<\/button>/g)].map((m) => m[1]);
const words = (html) => html.replace(/<style>[\s\S]*?<\/style>|<script>[\s\S]*?<\/script>|<svg[\s\S]*?<\/svg>|<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

test('the block is drawn in the chosen palette, Iris when none was picked', () => {
  assert.match(page({ kind: 'older' }), /background:#FDFDFE;color:#171A2C/);
  assert.match(page({ kind: 'older', dark: true }), /background:#0F1017;color:#EDEEF5/);
  assert.match(page({ kind: 'older', palette: 'classic' }), /background:#FFFFFF;color:#151310/);
  const classicDark = page({ kind: 'older', dark: true, palette: 'classic' });
  assert.match(classicDark, /background:#0F1113;color:#E4E6E9/);
  assert.match(classicDark, /button\.go\{background:#3D7A58;color:#F4F5F6\}/);
});

test('the block, app too old: update and download, or change server', () => {
  const html = page({ kind: 'older' });
  assert.match(words(html), /Update Varic to use this server/);
  assert.match(words(html), /varic\.acme\.com needs Varic 0\.3\.0 or later\. This app is 0\.2\.47\. Download the new version, install it, then open Varic again\./);
  assert.deepEqual(buttons(html), ['Download Varic', 'Change server…', 'Use this computer']);
  assert.match(words(html), /App 0\.2\.47 · Server 0\.3\.1 · https:\/\/varic\.acme\.com/);
  const none = page({ kind: 'older', canDownload: false });
  assert.deepEqual(buttons(none), ['Check again', 'Change server…', 'Use this computer'], 'never a page with no way on');
  assert.match(words(none), /Ask whoever runs varic\.acme\.com where to get it\./);
});

test('the block, app too new: download the app for the server\'s version, check again, or change server', () => {
  const html = page({ kind: 'newer', serverVersion: '0.2.47', appVersion: '0.3.0' });
  assert.match(words(html), /This app is newer than your server/);
  assert.match(words(html), /This app is Varic 0\.3\.0\. varic\.acme\.com is on 0\.2\.47\. Download the app for that version, or ask whoever runs varic\.acme\.com to update it\./);
  assert.deepEqual(buttons(html), ['Download Varic 0.2', 'Check again', 'Change server…', 'Use this computer']);
  assert.match(html, /<button[^>]*autofocus[^>]*>Download Varic 0\.2/);
  assert.deepEqual(buttons(page({ kind: 'newer', locked: true })), ['Download Varic 0.3', 'Check again', 'Use this computer']);
  // No feed to download from: the server is behind, and that is all the app can say.
  const none = page({ kind: 'newer', canDownload: false, serverVersion: '0.2.47', appVersion: '0.3.0' });
  assert.match(words(none), /Your server needs an update/);
  assert.match(words(none), /This app is Varic 0\.3\.0\. varic\.acme\.com is on 0\.2\.47, which is older\. Ask whoever runs varic\.acme\.com to update it, or use another server\./);
  assert.deepEqual(buttons(none), ['Check again', 'Change server…', 'Use this computer']);
});

test('the block never names a kind of server: a server is its host', () => {
  for (const kind of ['older', 'newer']) for (const canDownload of [true, false]) assert.doesNotMatch(page({ kind, canDownload }), /Varic Cloud/);
  assert.doesNotMatch(require('fs').readFileSync(require.resolve('../lib/versiongate.js'), 'utf8'), /isCloud|Varic Cloud/);
});

test('the block under MDM: no Change server, and it says who manages it', () => {
  for (const kind of ['older', 'newer']) {
    const html = page({ kind, locked: true });
    assert.ok(!buttons(html).includes('Change server…'), kind);
    assert.ok(buttons(page({ kind, locked: true, canDownload: false })).length > 0, `${kind}: still a way on`);
    assert.match(words(html), /Your organisation manages this app's server\./);
  }
});

test('the block page: text only, a CSP, no bridge, asks only by ASK, primary first and focused', () => {
  const html = page({ kind: 'older', host: '<b>h', name: '<i>n', origin: 'https://x"><script>', appVersion: '<s>', serverVersion: '"q' });
  for (const raw of ['<b>h', '<i>n', '"><script>', '<s>']) assert.ok(!html.includes(raw), raw);
  assert.match(html, /Content-Security-Policy/);
  assert.match(html, /<html lang="en">/);
  assert.match(html, /<main>/);
  assert.ok(!html.includes('window.varic'));
  const targets = [...html.matchAll(/ask\('([a-z]+)'\)/g)].map((m) => m[1]);
  assert.deepEqual([...new Set(targets)].sort(), ['download', 'open', 'personal']);
  assert.ok(html.includes(JSON.stringify(ASK)));
  assert.match(page({ kind: 'newer', canDownload: false }), /ask\('recheck'\)/);
  assert.match(page({ kind: 'newer', canDownload: false }), /b\.focus\(\)/, 'Check again keeps the focus once it answers');
  assert.match(html, /<button[^>]*autofocus[^>]*>Download Varic/);
});

test('the block copy names no AI vendor or model', () => {
  for (const over of [{ kind: 'older' }, { kind: 'older', canDownload: false }, { kind: 'newer' }, { kind: 'newer', canDownload: false }, { kind: 'older', locked: true }]) {
    assert.doesNotMatch(words(page(over)), /claude|anthropic|openai|gpt|gemini|llama|mistral|qwen/i);
  }
});

test('downloadUrl: the build feed\'s versions page at the server\'s version and this platform', () => {
  assert.equal(gate.downloadUrl('https://varic.example/desktop', '0.2.45', 'linux-x64'), 'https://varic.example/desktop/versions.html?v=0.2.45&platform=linux-x64');
  assert.equal(gate.downloadUrl('https://varic.example/desktop/', '0.3.0-rc.1', null), 'https://varic.example/desktop/versions.html?v=0.3.0-rc.1');
  assert.equal(gate.downloadUrl('http://varic.example/desktop', '0.2.45', 'linux-x64'), null, 'never a plain-http link');
  assert.equal(gate.downloadUrl(null, '0.2.45', 'linux-x64'), null, 'a build with no feed (dev) has nothing to link');
  assert.equal(gate.downloadUrl('https://varic.example/desktop', 'v0.2.45&x=1', 'linux-x64'), null, 'a version release.py would not accept is no link');
});
