// Where the cloud view may go (lib/cloudview.js): the origin lock, no window of its own (GitHub's
// consent screen included), the permissions the hosted page may have, and which deep links are its.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const {
  hostedOrigin, decide, cloudDestination, allowPermission, withoutTwin,
} = require('../lib/cloudview');
const { HOSTED, PAGE, rig, event } = require('./cloudview_kit');

// ── the origin lock ──────────────────────────────────────────────────────────

test('the hosted origin: https, or http on this machine only', async () => {
  const table = [
    ['https://uat.varic.ai', 'https://uat.varic.ai'],
    ['https://uat.varic.ai/', 'https://uat.varic.ai'],
    ['https://app.varic.ai/api', 'https://app.varic.ai'],
    ['https://self.example:8443', 'https://self.example:8443'],
    ['http://127.0.0.1:8001', 'http://127.0.0.1:8001'],
    ['http://localhost:8001', 'http://localhost:8001'],
    ['http://uat.varic.ai', null],
    ['http://127.0.0.1.evil.com', null],
    ['http://localhost.evil.com', null],
    ['https://user:pw@uat.varic.ai', null],
    ['http://127.0.0.1@evil.com', null],
    ['file:///etc/passwd', null],
    ['javascript:alert(1)', null],
    ['data:text/html,x', null],
    ['', null],
    [null, null],
    [undefined, null],
  ];
  for (const [input, want] of table) assert.equal(hostedOrigin(input), want, String(input));
});

// allow = load it in the window · external = hand to the system browser · deny = drop.
const DECISIONS = [
  ['https://uat.varic.ai/', 'allow'],
  ['https://uat.varic.ai/login?next=%2Fdevtools', 'allow'],
  ['https://UAT.VARIC.AI/devtools/projects', 'allow'],
  ['https://uat.varic.ai:443/x', 'allow'],
  ['https://uat.varic.ai.evil.com/', 'external'],
  ['https://evil.com/uat.varic.ai', 'external'],
  ['https://uat.varic.ai@evil.com/', 'external'],
  ['https://uat.varic.ai:pw@evil.com/', 'external'],
  ['https://uat.varic.ai%2eevil.com/', 'external'],
  ['https://xuat.varic.ai/', 'external'],
  ['https://varic.ai/', 'external'],
  ['https://prod.varic.ai/', 'external'],
  ['https://uat.varic.ai:8443/', 'external'],
  ['https://github.com/login/oauth/authorize?client_id=x', 'external'],
  ['http://uat.varic.ai/', 'deny'],
  ['http://evil.com/', 'deny'],
  ['javascript:alert(1)', 'deny'],
  ['data:text/html,<script>alert(1)</script>', 'deny'],
  ['file:///etc/passwd', 'deny'],
  ['blob:https://uat.varic.ai/5f1c', 'deny'],
  ['about:blank', 'deny'],
  ['varic://open?project_id=1', 'deny'],
  ['mailto:a@b.c', 'deny'],
  ['//evil.com/x', 'deny'],
  ['not a url', 'deny'],
  ['', 'deny'],
  [null, 'deny'],
];

test('origin lock: the decision for every kind of url', async () => {
  for (const [url, want] of DECISIONS) assert.equal(decide(HOSTED, url), want, String(url));
});

test('origin lock, dev: an http stand-in on this machine is its own origin and nothing wider', async () => {
  const local = 'http://127.0.0.1:8001';
  assert.equal(decide(local, 'http://127.0.0.1:8001/login'), 'allow');
  assert.equal(decide(local, 'http://127.0.0.1:8002/'), 'deny');
  assert.equal(decide(local, 'http://localhost:8001/'), 'deny');
  assert.equal(decide(local, 'http://127.0.0.1:8001@evil.com/'), 'deny');
  assert.equal(decide(local, 'http://127.0.0.1.evil.com:8001/'), 'deny');
  assert.equal(decide(local, 'https://127.0.0.1.evil.com/'), 'external');
});

test('navigation and redirects obey the table; what leaves goes to the browser, once', async () => {
  for (const name of ['will-navigate', 'will-redirect']) {
    const { cloud, views, opened } = await rig();
    cloud.open(PAGE);
    const on = views[0].webContents.handlers[name];
    const cases = [
      ['https://uat.varic.ai/devtools?project_id=4', false, []],
      ['https://uat.varic.ai.evil.com/', true, ['https://uat.varic.ai.evil.com/']],
      ['javascript:alert(1)', true, []],
      ['file:///etc/passwd', true, []],
    ];
    for (const [url, prevented, launched] of cases) {
      const e = event();
      opened.length = 0;
      on(e, url, false, true);
      assert.equal(e.prevented, prevented, `${name} ${url}`);
      assert.deepEqual(opened, launched, `${name} ${url}`);
    }
  }
});

test('a redirect inside a frame is the page\'s own business, as in a browser', async () => {
  const { cloud, views, opened } = await rig();
  cloud.open(PAGE);
  const e = event();
  views[0].webContents.handlers['will-redirect'](e, 'https://youtube.com/embed/x', false, false);
  assert.equal(e.prevented, false);
  assert.deepEqual(opened, []);
});

test('window.open makes no window, same-origin included', async () => {
  const { cloud, views, opened } = await rig();
  cloud.open(PAGE);
  const open = views[0].webContents.openHandler;
  assert.deepEqual(open({ url: 'https://github.com/apps/varic' }), { action: 'deny' });
  assert.deepEqual(opened, ['https://github.com/apps/varic']);
  assert.deepEqual(open({ url: 'https://uat.varic.ai/open' }), { action: 'deny' });
  assert.deepEqual(open({ url: 'javascript:alert(1)' }), { action: 'deny' });
  assert.deepEqual(open({ url: 'file:///etc/passwd' }), { action: 'deny' });
  assert.deepEqual(opened, ['https://github.com/apps/varic'], 'only an https link to another site is launched');
});

// ── GitHub Connect ────────────────────────────────────────────────────────────
// The hosted page opens GitHub's consent screen with window.open and polls for the grant. It
// used to get a child window here, which made the user sign in to GitHub a second time inside
// the app (and "Sign in with Google" there could not finish). It is an https url on another
// site like any other: the system browser has it, and the hosted callback signs that browser in.
const CONSENT = [
  'https://github.com/login/oauth/authorize?client_id=Iv1.x&redirect_uri=https%3A%2F%2Fuat.varic.ai%2Fcb&state=s',
  'https://github.com/apps/local-varic/installations/select_target?state=s',
  'https://github.com/apps/local-varic/installations/new?state=s',
];

test('GitHub\'s consent pages leave for the system browser and make no window', async () => {
  for (const url of CONSENT) {
    const { cloud, views, opened } = await rig();
    cloud.open(PAGE);
    assert.deepEqual(views[0].webContents.openHandler({ url }), { action: 'deny' }, url);
    assert.deepEqual(opened, [url], 'handed to the system browser, once');
  }
});

test('The view registers no child-window handling', async () => {
  const { cloud, views } = await rig();
  cloud.open(PAGE);
  assert.equal(views[0].webContents.handlers['did-create-window'], undefined);
});

test('the opener is read when it is used, so the shell\'s own refusals still apply', async () => {
  const { ctx, cloud, views } = await rig();
  cloud.open(PAGE);
  const later = [];
  ctx.shell.openExternal = async (url) => { later.push(url); };
  views[0].webContents.openHandler({ url: 'https://docs.varic.ai/' });
  assert.deepEqual(later, ['https://docs.varic.ai/']);
});

test('permissions: the microphone and copy, for the hosted origin, and nothing else', async () => {
  const yes = [
    ['media', 'https://uat.varic.ai/devtools', ['audio']],
    ['clipboard-sanitized-write', 'https://uat.varic.ai/devtools', undefined],
  ];
  const no = [
    ['media', 'https://uat.varic.ai/devtools', ['video']],
    ['media', 'https://uat.varic.ai/devtools', ['audio', 'video']],
    ['media', 'https://uat.varic.ai/devtools', []],
    ['media', 'https://uat.varic.ai/devtools', undefined],
    ['media', 'https://uat.varic.ai.evil.com/', ['audio']],
    ['media', 'https://uat.varic.ai@evil.com/', ['audio']],
    ['clipboard-sanitized-write', 'https://evil.com/', undefined],
    ['clipboard-read', 'https://uat.varic.ai/', undefined],
    ['geolocation', 'https://uat.varic.ai/', undefined],
    ['notifications', 'https://uat.varic.ai/', undefined],
    ['openExternal', 'https://uat.varic.ai/', undefined],
    ['display-capture', 'https://uat.varic.ai/', undefined],
    ['fullscreen', 'https://uat.varic.ai/', undefined],
  ];
  for (const [p, url, types] of yes) assert.equal(allowPermission(HOSTED, p, url, types), true, `${p} ${url} ${types}`);
  for (const [p, url, types] of no) assert.equal(allowPermission(HOSTED, p, url, types), false, `${p} ${url} ${types}`);
});

test('the partition\'s permission handlers are the function above, wired', async () => {
  const { cloud, views } = await rig();
  cloud.open(PAGE);
  const { request, check } = views[0].session;
  const ask = (permission, details) => { let got; request({}, permission, (v) => { got = v; }, details); return got; };
  assert.equal(ask('media', { requestingUrl: 'https://uat.varic.ai/x', mediaTypes: ['audio'] }), true);
  assert.equal(ask('media', { requestingUrl: 'https://uat.varic.ai/x', mediaTypes: ['video'] }), false);
  assert.equal(ask('media', { requestingUrl: 'https://evil.com/x', mediaTypes: ['audio'] }), false);
  assert.equal(ask('geolocation', { requestingUrl: 'https://uat.varic.ai/x' }), false);
  assert.equal(ask('media', undefined), false);
  assert.equal(check({}, 'media', 'https://uat.varic.ai/', { mediaType: 'audio' }), true);
  assert.equal(check({}, 'media', 'https://uat.varic.ai/', { mediaType: 'video' }), false);
  assert.equal(check({}, 'media', 'https://evil.com/', { mediaType: 'audio' }), false);
  assert.equal(check({}, 'geolocation', 'https://uat.varic.ai/', {}), false);
  assert.equal(check(null, 'media', '', undefined), false);
});

// ── deep links ───────────────────────────────────────────────────────────────

test('deep links: which destinations are a hosted project, and so the cloud view\'s', async () => {
  const table = [
    ['/devtools?project_id=3&tab=workflows&run=9', '/devtools?project_id=3&tab=workflows&run=9'],
    ['/devtools?project_id=3', '/devtools?project_id=3'],
    // There are no twins: the key the extension still sends is dropped.
    ['/devtools?project_id=3&tab=chat&twin=7', '/devtools?project_id=3&tab=chat'],
    // No project named: that is the project list, and the list is the local page's.
    ['/devtools/projects?tab=settings&section=siteorigins&origin=https%3A%2F%2Fa.com', null],
    ['/devtools/projects?tab=integrations&section=github&twin=7', null],
    ['/devtools?tab=chat', null],
    // A bare varic://open means "bring the app up".
    ['/', null],
    ['', null],
    [null, null],
    ['//evil.com/devtools?project_id=3', null],
    ['https://evil.com/devtools?project_id=3', null],
    ['/settings?project_id=3', null],
  ];
  for (const [dest, want] of table) assert.equal(cloudDestination(dest), want, String(dest));
});

test('twin is dropped from every link, wherever it then goes', async () => {
  assert.equal(withoutTwin('/devtools/projects?tab=integrations&section=github&twin=7'), '/devtools/projects?tab=integrations&section=github');
  assert.equal(withoutTwin('/devtools/projects?tab=workflows&run=42&twin=33'), '/devtools/projects?tab=workflows&run=42');
  assert.equal(withoutTwin('/devtools?project_id=3&twin=7'), '/devtools?project_id=3');
  assert.equal(withoutTwin('/devtools?project_id=3'), '/devtools?project_id=3');
  assert.equal(withoutTwin('/'), '/');
  assert.equal(withoutTwin(null), null);
});

test('a hosted deep link opens that project in the main window\'s cloud view', async () => {
  const { ctx, cloud, views } = await rig();
  assert.equal(cloud.route('/devtools?project_id=3&tab=workflows'), true);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}/devtools?project_id=3&tab=workflows`]);
  assert.deepEqual(ctx.win.children, [views[0]]);
  assert.equal(cloud.route('/devtools?project_id=4'), true);
  assert.equal(views.length, 1);
});

// What the GitHub grant comes home as: the hosted callback's /open fires a bare `varic://open`.
// The view that started the round trip is still polling for the grant, so it must be left be.
test('a bare open leaves an open cloud view exactly as it is', async () => {
  const { ctx, cloud, views, sent } = await rig();
  cloud.open(PAGE);
  sent.length = 0;
  assert.equal(cloud.route('/'), false);
  assert.deepEqual(views[0].webContents.loaded, [`${HOSTED}${PAGE}`], 'not reloaded');
  assert.deepEqual(ctx.win.children, [views[0]], 'not taken away');
  assert.equal(cloud.contents(), views[0].webContents);
  assert.deepEqual(sent, []);
});

test('a link that is not a hosted project is left for the main page', async () => {
  const { cloud, views } = await rig();
  assert.equal(cloud.route('/'), false);
  assert.equal(cloud.route('/devtools/projects?tab=integrations'), false);
  assert.equal(cloud.route('/settings?project_id=3'), false);
  assert.equal(views.length, 0);
});

test('before the app has a window a link is not taken: the caller parks it', async () => {
  for (const win of [null, { isDestroyed: () => true }]) {
    const { cloud, views } = await rig({ win });
    assert.equal(cloud.route('/devtools?project_id=3'), false);
    assert.equal(views.length, 0);
  }
});

test('a hosted link with a server that is not https opens nothing', async () => {
  const { cloud, views } = await rig({ apiUrl: 'http://uat.varic.ai' });
  assert.equal(cloud.route('/devtools?project_id=3'), false);
  assert.equal(views.length, 0);
});
