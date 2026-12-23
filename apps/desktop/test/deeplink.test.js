// `varic://` parsing. This is a SECURITY test file as much as a behaviour one: the scheme
// is reachable by any web page in any browser, so most of what follows is about what the
// parser REFUSES rather than what it accepts.
const { test } = require('node:test');
const assert = require('node:assert');
const { parseDeepLink, parseConnect, connectWorkspace, deepLinkFromArgv } = require('../lib/deeplink');

// ── what it accepts ──────────────────────────────────────────────────────────

test('a build link becomes the in-app devtools destination', () => {
  assert.equal(
    parseDeepLink('varic://open?project_id=3&tab=workflows&run=wr_12ab'),
    '/devtools?project_id=3&tab=workflows&run=wr_12ab'
  );
});

test('the verb is accepted from either slot, because the OSes differ', () => {
  // 'varic://open?x' parses with hostname 'open'; 'varic:open?x' with pathname 'open'.
  assert.equal(parseDeepLink('varic://open?project_id=7'), '/devtools?project_id=7');
  assert.equal(parseDeepLink('varic:open?project_id=7'), '/devtools?project_id=7');
});

test('a bare open still means "bring the app up", landing on home', () => {
  assert.equal(parseDeepLink('varic://open'), '/');
  assert.equal(parseDeepLink('varic://open?'), '/');
});

test('a project with no run is the same link minus the run', () => {
  assert.equal(
    parseDeepLink('varic://open?project_id=3&tab=workflows'),
    '/devtools?project_id=3&tab=workflows'
  );
});

test('a no-project link with a tab lands on the project list, carrying the ask', () => {
  // The list is where the user picks a project; the frontend carries these keys through
  // the pick, so nothing the extension asked for is lost on the way.
  assert.equal(
    parseDeepLink('varic://open?tab=settings&section=siteorigins&origin=https%3A%2F%2Fshop.example.com'),
    '/devtools/projects?tab=settings&section=siteorigins&origin=https%3A%2F%2Fshop.example.com'
  );
  // A dev origin with a port is an origin too, up to the last port there is.
  for (const withPort of ['http://localhost:8899', 'http://localhost:5175', 'https://a.b:65535']) {
    assert.equal(
      parseDeepLink('varic://open?tab=settings&origin=' + encodeURIComponent(withPort)),
      '/devtools/projects?' + new URLSearchParams({ tab: 'settings', origin: withPort }).toString(),
      withPort
    );
  }
  // 200 chars is the ceiling, inclusive — built from labels a host may actually have.
  const atCeiling = 'https://' + ['a'.repeat(63), 'a'.repeat(63), 'a'.repeat(62), 'a'].join('.');
  assert.equal(atCeiling.length, 200);
  assert.equal(
    parseDeepLink('varic://open?tab=settings&origin=' + encodeURIComponent(atCeiling)),
    '/devtools/projects?' + new URLSearchParams({ tab: 'settings', origin: atCeiling }).toString()
  );
});

test('origin rides along with a project link like any other key', () => {
  assert.equal(
    parseDeepLink('varic://open?project_id=3&tab=settings&origin=https%3A%2F%2Fshop.example.com'),
    '/devtools?project_id=3&tab=settings&origin=https%3A%2F%2Fshop.example.com'
  );
});

test('the GitHub callback bounce lands on Integrations with the identity row focused', () => {
  // The cloud completes the App install (a laptop has no registrable redirect address) and
  // hands the browser to /open, which fires this. Without `integrations` on the tab
  // allowlist the tab is DROPPED and a no-project link lands on the app's home — the app
  // comes forward showing nothing about the connection the user just granted.
  assert.equal(
    parseDeepLink('varic://open?tab=integrations&section=github'),
    '/devtools?tab=integrations&section=github'
  );
});

// ── what it refuses ──────────────────────────────────────────────────────────

test('any scheme but varic: is refused', () => {
  for (const url of ['https://evil.example/open?project_id=1', 'file:///etc/passwd', 'javascript:alert(1)']) {
    assert.equal(parseDeepLink(url), null, url);
  }
});

test('an unknown verb is refused rather than guessed at', () => {
  assert.equal(parseDeepLink('varic://delete?project_id=1'), null);
  assert.equal(parseDeepLink('varic://open-project?project_id=1'), null);
});

test('a verb cannot carry a path — the destination is ours, never the link\'s', () => {
  // THE ATTACK THIS BLOCKS: if a link could name its own in-app path, a hostile page could
  // drive the packaged app to any route, including ones that act on a project.
  assert.equal(parseDeepLink('varic://open/../../settings?project_id=1'), null);
  assert.equal(parseDeepLink('varic://open/devtools?project_id=1'), null);
});

test('an unknown query key is dropped, not forwarded', () => {
  const dest = parseDeepLink('varic://open?project_id=3&redirect=https://evil.example&admin=1');
  assert.equal(dest, '/devtools?project_id=3');
});

test('an agent and its run open on the workspace Agents tab', () => {
  assert.equal(parseDeepLink('varic://open?tab=agents&agent=12&turn=40'), '/devtools?tab=agents&agent=12&turn=40');
  assert.equal(parseDeepLink('varic://open?tab=agents&agent=x&turn=0'), '/devtools?tab=agents');
});

test('a param that fails its validator is dropped, and the rest survives', () => {
  // tab is an allowlist: it chooses what the app DISPLAYS on arrival.
  assert.equal(parseDeepLink('varic://open?project_id=3&tab=../../etc'), '/devtools?project_id=3');
  // A dropped project_id leaves a no-project link with a tab: chat is the workspace's own.
  assert.equal(parseDeepLink('varic://open?project_id=abc&tab=chat'), '/devtools?tab=chat');
  // A project's tab with no project still lands on the list, to be picked.
  assert.equal(parseDeepLink('varic://open?project_id=abc&tab=workflows'), '/devtools/projects?tab=workflows');
  assert.equal(parseDeepLink('varic://open?tab=integrations&section=github'), '/devtools?tab=integrations&section=github');
  assert.equal(parseDeepLink('varic://open?project_id=3&run=' + 'x'.repeat(100)), '/devtools?project_id=3');
});

test('injection through a value cannot escape the query encoding', () => {
  const dest = parseDeepLink('varic://open?project_id=3&tab=workflows%26evil%3D1');
  // tab fails the allowlist once decoded, so it is dropped rather than re-emitted raw.
  assert.equal(dest, '/devtools?project_id=3');
});

test('origin is a bare scheme + host, never something the app could follow', () => {
  // It exists to be MATCHED against a project's site origins, so anything that is not a
  // plain origin is dropped — and the rest of the ask still lands on the list.
  const rest = '/devtools/projects?tab=settings&section=siteorigins';
  const overCeiling = 'https://' + ['a'.repeat(63), 'a'.repeat(63), 'a'.repeat(63), 'a'].join('.');
  assert.equal(overCeiling.length, 201);
  for (const bad of [
    'https://shop.example.com/cart', // path
    'https://Shop.example.com', // uppercase host
    'https://a@b.c', // userinfo
    'https://shop.example.com?x=1', // query
    'https://shop.example.com#top', // fragment
    'javascript:alert(1)',
    'ftp://shop.example.com',
    'https://', // no host
    overCeiling,
    // Host labels are DNS labels: no empty label, no leading or trailing hyphen or dot.
    'https://.',
    'https://-',
    'https://a..b',
    'https://a.b.',
    'https://-a.b',
    'https://a-.b',
    // A port is 1..65535 — the regex's \d{1,5} alone would let these through.
    'https://a.b:0',
    'https://a.b:99999',
  ]) {
    assert.equal(
      parseDeepLink('varic://open?tab=settings&section=siteorigins&origin=' + encodeURIComponent(bad)),
      rest,
      bad
    );
  }
});

test('without a tab there is nothing to carry, so a no-project link still lands on home', () => {
  assert.equal(parseDeepLink('varic://open?origin=https%3A%2F%2Fshop.example.com'), '/');
  assert.equal(parseDeepLink('varic://open?section=siteorigins'), '/');
  assert.equal(parseDeepLink('varic://open?run=42'), '/');
});

test('garbage in is null out, never a throw', () => {
  for (const bad of ['', 'not a url', null, undefined, 42, {}, 'varic://']) {
    assert.equal(parseDeepLink(bad), null, String(bad));
  }
});

// ── argv extraction (windows / linux delivery) ───────────────────────────────

test('the link is found anywhere in argv, not just last', () => {
  // Chromium appends its own switches, so indexing from the end is wrong.
  const argv = ['/path/varic', '--allow-file-access', 'varic://open?project_id=9', '--no-sandbox'];
  assert.equal(deepLinkFromArgv(argv), 'varic://open?project_id=9');
});

test('an argv with no link answers null', () => {
  assert.equal(deepLinkFromArgv(['/path/varic', '--no-sandbox']), null);
  assert.equal(deepLinkFromArgv(null), null);
});

test('end to end: the argv of a cold start resolves to a destination', () => {
  const argv = ['/path/varic', 'varic://open?project_id=4&tab=chat'];
  assert.equal(parseDeepLink(deepLinkFromArgv(argv)), '/devtools?project_id=4&tab=chat');
});

// ── connect: the one verb that carries a host ────────────────────────────────

test('a connect link hands over its one server value as it came; nothing else is read', () => {
  assert.equal(parseConnect('varic://connect?server=https%3A%2F%2Fvaric.acme.com'), 'https://varic.acme.com');
  assert.equal(parseConnect('varic://connect?server=https://varic.acme.com&path=/devtools&project_id=1'), 'https://varic.acme.com');
  assert.equal(parseConnect('varic:connect?server=https://xn--vric-qoa.example'), 'https://xn--vric-qoa.example');
  // Not judged here: lib/server.js refuses what it cannot use, aloud.
  assert.equal(parseConnect('varic://connect?server=http://evil.example'), 'http://evil.example');
});

test('a connect link may name one workspace, as a plain id', () => {
  const of = (q) => connectWorkspace(`varic://connect?server=https://a.example${q}`);
  assert.equal(of('&workspace=12'), 12);
  for (const q of ['', '&workspace=', '&workspace=0', '&workspace=-1', '&workspace=1e3', '&workspace=../1', '&workspace=1234567890123', '&workspace=1&workspace=2']) assert.equal(of(q), null, q);
  assert.equal(connectWorkspace('varic://open?workspace=12'), null);
});

test('a connect link naming no server, or two, names none', () => {
  assert.equal(parseConnect('varic://connect'), '');
  assert.equal(parseConnect('varic://connect?host=https://a.example'), '');
  assert.equal(parseConnect('varic://connect?server=https://a.example&server=https://b.example'), '');
});

test('connect and open are separate verbs: neither parses as the other', () => {
  assert.equal(parseConnect('varic://open?server=https://a.example'), null);
  assert.equal(parseDeepLink('varic://connect?server=https://a.example'), null);
  assert.equal(parseConnect('varic://connect/extra?server=https://a.example'), null);
  assert.equal(parseConnect('https://connect?server=https://a.example'), null);
  assert.equal(parseConnect(null), null);
});

// The verb slot is the verb: a user, password or port riding on it is not a varic link.
test('a verb carrying userinfo or a port is refused, for both verbs', () => {
  for (const raw of ['varic://user@connect?server=https://a.example', 'varic://u:p@connect?server=https://a.example', 'varic://connect:80?server=https://a.example']) {
    assert.equal(parseConnect(raw), null, raw);
  }
  for (const raw of ['varic://user@open?project_id=1', 'varic://open:443?project_id=1']) {
    assert.equal(parseDeepLink(raw), null, raw);
  }
});

test('the scheme and the verb are read in any case, for both verbs', () => {
  assert.equal(parseConnect('VARIC://CONNECT?server=https://a.example'), 'https://a.example');
  assert.equal(parseConnect('varic:Connect?server=https://a.example'), 'https://a.example');
  assert.equal(parseDeepLink('VARIC://OPEN?project_id=3'), '/devtools?project_id=3');
  assert.equal(deepLinkFromArgv(['/path/varic', 'VARIC://connect?server=https://a.example']), 'VARIC://connect?server=https://a.example');
  // The key stays exact: `SERVER` is not `server`.
  assert.equal(parseConnect('varic://connect?SERVER=https://a.example'), '');
});

// ── the lane's scheme: Varic UAT answers `varic-uat://`, Varic answers `varic://` ──

test('each app reads its own scheme and refuses the other app\'s', () => {
  assert.equal(parseDeepLink('varic-uat://open?project_id=3', 'varic-uat'), '/devtools?project_id=3');
  assert.equal(parseConnect('varic-uat://connect?server=https://a.example', 'varic-uat'), 'https://a.example');
  assert.equal(parseDeepLink('varic://open?project_id=3', 'varic-uat'), null);
  assert.equal(parseConnect('varic://connect?server=https://a.example', 'varic-uat'), null);
  assert.equal(parseDeepLink('varic-uat://open?project_id=3'), null);
  assert.equal(parseConnect('varic-uat://connect?server=https://a.example'), null);
});

test('argv carries the app\'s own scheme only', () => {
  const argv = ['/path/varic', 'varic://open?project_id=1', 'VARIC-UAT://open?project_id=2'];
  assert.equal(deepLinkFromArgv(argv, 'varic-uat'), 'VARIC-UAT://open?project_id=2');
  assert.equal(deepLinkFromArgv(['/path/varic', 'varic-uat://open'], 'varic'), null);
});

// ── varic://github: GitHub's answer, in its exact shape or not at all ─────────

const { parseGithub } = require('../lib/deeplink');
const GH_STATE = 'eyJ1c2VyX2lkIjo3fQ:1abcDE:sig-nature_0123456789';

test('a github link yields its four keys and drops every other', () => {
  const q = new URLSearchParams({ state: GH_STATE, code: 'c0de', installation_id: '77', setup_action: 'install', next: '//evil' });
  assert.deepEqual(parseGithub(`varic://github?${q}`), { state: GH_STATE, code: 'c0de', installation_id: '77', setup_action: 'install' });
  assert.deepEqual(parseGithub(`varic-uat://github?state=${GH_STATE}`, 'varic-uat'), { state: GH_STATE });
});

test('a github link with no state, a key out of shape or a key twice is refused whole', () => {
  for (const q of ['', 'code=c', 'state=short', `state=${GH_STATE}&code=a%20b`, `state=${GH_STATE}&code=a&code=b`,
    `state=${GH_STATE}&installation_id=x`, `state=${GH_STATE}&setup_action=delete`, `state=${GH_STATE}${'a'.repeat(2000)}`]) {
    assert.equal(parseGithub(`varic://github?${q}`), null, q.slice(0, 80));
  }
  for (const raw of [`varic://open?state=${GH_STATE}`, `varic://github/x?state=${GH_STATE}`, `https://github?state=${GH_STATE}`, `varic-uat://github?state=${GH_STATE}`]) {
    assert.equal(parseGithub(raw), null, raw.slice(0, 40));
  }
});
