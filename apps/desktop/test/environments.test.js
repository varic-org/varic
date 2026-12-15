// Environment lanes: ONE symbol picks a whole row, so a build can never point its
// API at one environment and its OTA feed at another — and NO hostname lives in the
// table: deployed lanes come from the build env, by variable name.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { LANES, laneNames, lanesFor, resolveEnvironment } = require('../lib/environments');
const { resolveLane } = require('../lib/buildconfig');

// A build environment with every deployed host configured. Example hosts on purpose:
// a real deployment's name belongs in apps/desktop/.env, never in this repo.
const HOSTS = {
  VARIC_LANE_UAT_API_URL: 'https://staging.example.test',
  VARIC_LANE_UAT_OTA_BASE: 'https://staging.example.test/desktop',
  VARIC_LANE_PRODUCTION_API_URL: 'https://app.example.test',
  VARIC_LANE_PRODUCTION_OTA_BASE: 'https://example.test/desktop/prod',
};

test('local dev talks to the LOCAL django stack, never a deployed host', () => {
  const lane = resolveEnvironment('local', {});
  assert.equal(lane.apiUrl, 'http://localhost:5175');
});

test('every lane with a default server names a distinct API host', () => {
  const urls = laneNames().map((n) => resolveEnvironment(n, HOSTS).apiUrl).filter(Boolean);
  assert.equal(urls.length, 2);
  assert.equal(new Set(urls).size, urls.length);
});

// The public app is self-host only: it ships with no server and asks on first launch
// (lib/serverchoose.js welcome). No build variable can give it one.
test('production has no default server, even with VARIC_LANE_PRODUCTION_API_URL set', () => {
  assert.equal(lanesFor(HOSTS).production.apiUrl, null);
  const lane = resolveEnvironment('production', HOSTS);
  assert.equal(lane.apiUrl, null);
  assert.equal(lane.shellManifestUrl, 'https://example.test/desktop/prod/shell-manifest.json', 'it still updates from its feed');
  assert.throws(() => resolveEnvironment('production', {}), /VARIC_LANE_PRODUCTION_OTA_BASE/);
});

test('OTA urls are DERIVED from otaBase, so the pair cannot be mismatched', () => {
  for (const name of laneNames()) {
    const lane = resolveEnvironment(name, HOSTS);
    if (!lane.otaBase) continue;
    assert.ok(lane.uiManifestUrl.startsWith(lane.otaBase));
    assert.ok(lane.shellManifestUrl.startsWith(lane.otaBase));
    assert.ok(lane.downloadPageUrl.startsWith(lane.otaBase));
  }
});

test('local has NO ota feed — dev must never self-update', () => {
  const lane = resolveEnvironment('local', {});
  assert.equal(lane.otaBase, null);
  assert.equal(lane.uiManifestUrl, null);
  assert.equal(lane.shellManifestUrl, null);
});

// VARIC_LANE_LOCAL_API_URL exists for ONE reason: two git worktrees running their own
// docker stacks on different ports. Unset — every plain clone — it must be the stack's
// front door on its default port (5175), NOT the backend's 8001: the backend port serves
// no sign-in page, and GitHub's return trip lands outside the window's one origin.

test('an unset VARIC_LANE_LOCAL_API_URL leaves local on the default front door', () => {
  assert.equal(lanesFor({}).local.apiUrl, 'http://localhost:5175');
  assert.equal(lanesFor({ VARIC_LANE_LOCAL_API_URL: '' }).local.apiUrl, 'http://localhost:5175');
  assert.equal(lanesFor({ VARIC_LANE_LOCAL_API_URL: '  ' }).local.apiUrl, 'http://localhost:5175');
});

test('a worktree can move the local stack to its own port', () => {
  const lane = resolveEnvironment('local', { VARIC_LANE_LOCAL_API_URL: 'http://localhost:8101' });
  assert.equal(lane.apiUrl, 'http://localhost:8101');
});

test('local strips a trailing slash the same way the deployed lanes do', () => {
  const lane = resolveEnvironment('local', { VARIC_LANE_LOCAL_API_URL: 'http://localhost:8101/' });
  assert.equal(lane.apiUrl, 'http://localhost:8101');
});

test('overriding the local port does NOT give local an OTA feed', () => {
  const lane = resolveEnvironment('local', {
    VARIC_LANE_LOCAL_API_URL: 'http://localhost:8101',
    VARIC_LANE_LOCAL_OTA_BASE: 'https://evil.example.test/desktop',
  });
  assert.equal(lane.otaBase, null);
  assert.equal(lane.uiManifestUrl, null);
  assert.equal(lane.shellManifestUrl, null);
  assert.equal(lane.downloadPageUrl, null);
});

// The local lane's origin has one source (VARIC_LANE_LOCAL_API_URL, read by the table above):
// the server dev.sh waits for is the one this table gives the app.
test('dev.sh names no port of its own for the local lane', () => {
  const sh = fs.readFileSync(require.resolve('../dev.sh'), 'utf8');
  assert.ok(!/localhost:8001/.test(sh));
  assert.match(sh, /require\('\.\/lib\/environments'\)\.resolveEnvironment\('local'\)\.apiUrl/);
});

test('no hostname lives in the table: deployed lanes come entirely from the env', () => {
  const bare = lanesFor({});
  assert.equal(bare.uat.apiUrl, null);
  assert.equal(bare.production.apiUrl, null);
  const src = fs.readFileSync(require.resolve('../lib/environments'), 'utf8');
  assert.ok(!/https?:\/\/(?!localhost)/.test(src), 'environments.js must not carry a remote host');
  assert.ok(Object.keys(LANES).length === 3, 'the load-time table keeps the three lane names');
});

test('a uat lane with no configured host THROWS naming the variable to set', () => {
  assert.throws(() => resolveEnvironment('uat', {}), /VARIC_LANE_UAT_API_URL/);
  assert.throws(() => resolveEnvironment('uat', { VARIC_LANE_UAT_OTA_BASE: 'https://staging.example.test/desktop' }), /VARIC_LANE_UAT_API_URL/);
});

test('a trailing slash on a configured host is dropped so derived urls stay clean', () => {
  const lane = resolveEnvironment('uat', {
    ...HOSTS, VARIC_LANE_UAT_OTA_BASE: 'https://staging.example.test/desktop/',
  });
  assert.equal(lane.uiManifestUrl, 'https://staging.example.test/desktop/ui-manifest.json');
});

test('an unknown lane THROWS rather than falling back', () => {
  assert.throws(() => resolveEnvironment('staging', HOSTS), /unknown lane/);
  assert.throws(() => resolveEnvironment(undefined, HOSTS), /unknown lane/);
});

// ── resolveLane precedence ──────────────────────────────────────────────────

test('unpackaged defaults to local', () => {
  assert.equal(resolveLane({ packaged: false, env: {} }).env, 'local');
});

test('unpackaged honours VARIC_ENV and reads that lane\'s hosts from the same env', () => {
  const lane = resolveLane({ packaged: false, env: { VARIC_ENV: 'uat', ...HOSTS } });
  assert.equal(lane.env, 'uat');
  assert.equal(lane.apiUrl, HOSTS.VARIC_LANE_UAT_API_URL);
});

test('unpackaged VARIC_ENV=uat with no hosts configured fails by name', () => {
  assert.throws(
    () => resolveLane({ packaged: false, env: { VARIC_ENV: 'uat' } }),
    /VARIC_LANE_UAT_API_URL/,
  );
});

// Inverted vs the voice token ON PURPOSE: a shipped build's backend must not be
// changeable by an env var, or "which account database is this customer in"
// becomes ambient state. The bake carries the whole ROW, since a packaged app has
// no build env left to resolve a name against.
const BAKED = {
  env: 'uat',
  apiUrl: HOSTS.VARIC_LANE_UAT_API_URL,
  otaBase: HOSTS.VARIC_LANE_UAT_OTA_BASE,
  label: 'UAT',
};

test('a packaged build IGNORES VARIC_ENV and the env hosts, and uses the baked row', () => {
  const lane = resolveLane({
    packaged: true,
    env: { VARIC_ENV: 'local', VARIC_LANE_UAT_API_URL: 'https://wrong.example.test' },
    readBaked: () => BAKED,
  });
  assert.equal(lane.env, 'uat');
  assert.equal(lane.apiUrl, HOSTS.VARIC_LANE_UAT_API_URL);
  assert.equal(lane.uiManifestUrl, `${HOSTS.VARIC_LANE_UAT_OTA_BASE}/ui-manifest.json`);
});

// The lane is the build's DEFAULT server; lib/server.js picks the one in use. Packaged, an env
// var moves neither: only a stored, confirmed choice (or MDM) does.
test('packaged: the baked lane is the default server, and only a stored choice moves off it', () => {
  const server = require('../lib/server');
  const dir = fs.mkdtempSync(path.join(require('os').tmpdir(), 'varic-env-'));
  try {
    const env = { VARIC_ENV: 'local', VARIC_LANE_LOCAL_API_URL: 'http://localhost:9999' };
    const lane = resolveLane({ packaged: true, env, readBaked: () => BAKED });
    assert.equal(server.resolve({ baseDir: dir, fallback: lane }).origin, HOSTS.VARIC_LANE_UAT_API_URL);
    server.remember(dir, 'https://varic.acme.com', 'link');
    assert.equal(server.resolve({ baseDir: dir, fallback: lane }).origin, 'https://varic.acme.com');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('a packaged build with NO baked lane refuses to start', () => {
  assert.throws(
    () => resolveLane({ packaged: true, env: {}, readBaked: () => null }),
    /no baked environment/,
  );
});

test('a packaged build whose bake carries a name but no host refuses to start — production excepted', () => {
  assert.throws(
    () => resolveLane({ packaged: true, env: {}, readBaked: () => ({ env: 'uat' }) }),
    /no API url/,
  );
  const prod = resolveLane({ packaged: true, env: {}, readBaked: () => ({ env: 'production', apiUrl: null, otaBase: 'https://example.test/desktop/prod', label: '' }) });
  assert.deepEqual([prod.env, prod.apiUrl, prod.otaBase], ['production', null, 'https://example.test/desktop/prod']);
});

// A fresh dev venv must hold what the desktop server imports, and the Chromium chat's PDFs use.
test('dev.sh probes the desktop deps and installs Playwright\'s Chromium without failing offline', () => {
  const sh = fs.readFileSync(require.resolve('../dev.sh'), 'utf8');
  assert.match(sh, /import django, gunicorn, cryptography, requests, claude_agent_sdk, websockets, slack_sdk, playwright'/);
  assert.match(sh, /if ! "\$PY" -m playwright install chromium-headless-shell[^\n]*; then\n\s*echo "⚠/);
});
