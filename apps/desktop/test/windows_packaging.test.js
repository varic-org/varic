// What a packaged Windows app is built from, as far as a machine that is not Windows can
// say: where the bundled Python sits, that the build's CLI gate looks for what Windows can
// start, which bash runs the bundle scripts, and the installer's own settings.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const hostenv = require('../lib/hostenv');
const { assertBundledClis, bashCommand, cliPins } = require('../scripts/before-pack');

const DESKTOP = path.resolve(__dirname, '..');

function tmp(t, prefix) {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), prefix)));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

// ── the bundled Python ──────────────────────────────────────────────────────

// python-build-standalone's two layouts, as its archives unpack: `bin/python3` everywhere
// but Windows, `python.exe` at the root there.
const LAYOUTS = { darwin: ['bin', 'python3'], linux: ['bin', 'python3'], win32: ['python.exe'] };

test('the bundled Python is found in the layout its platform\'s archive has', (t) => {
  const before = process.resourcesPath;
  t.after(() => { process.resourcesPath = before; });
  for (const [platform, rel] of Object.entries(LAYOUTS)) {
    const root = tmp(t, 'varic-pyrt-');
    process.resourcesPath = root;
    const real = path.join(root, 'py-runtime', ...rel);
    fs.mkdirSync(path.dirname(real), { recursive: true });
    fs.writeFileSync(real, '');
    assert.equal(hostenv.bundledPython(platform), real, platform);
    // The other layout is not there: the app must not report this runtime as complete.
    const other = platform === 'win32' ? 'linux' : 'win32';
    assert.equal(fs.existsSync(hostenv.bundledPython(other)), false, `${platform} runtime read as ${other}`);
  }
});

test('bundle-python.sh builds the interpreter where the app looks for it', () => {
  const script = fs.readFileSync(path.join(DESKTOP, 'scripts', 'bundle-python.sh'), 'utf8');
  assert.match(script, /PYBIN="\$\{RUNTIME_DIR\}\/\$\{PY_IN_RUNTIME\}"/);
  assert.match(script, /^PY_IN_RUNTIME="bin\/python3"$/m);
  const windows = script.split('\n').find((l) => l.includes('x86_64-pc-windows-msvc'));
  assert.ok(windows && windows.includes('PY_IN_RUNTIME="python.exe"'), 'the Windows target sets python.exe');
});

// One archive per machine the app is built on. A machine missing here stops its build at the
// first line; one pointed at another machine's archive builds an app that cannot start.
test('bundle-python.sh names an archive for every machine CI builds on', () => {
  const script = fs.readFileSync(path.join(DESKTOP, 'scripts', 'bundle-python.sh'), 'utf8');
  const table = {};
  for (const [, unames, target] of script.matchAll(/^\s+([\w*|-]+)\)\s+PY_TARGET="([\w-]+)"/gm)) {
    for (const u of unames.split('|')) table[u] = target;
  }
  assert.deepEqual(table, {
    'Darwin-arm64': 'aarch64-apple-darwin',
    'Darwin-x86_64': 'x86_64-apple-darwin',
    'Linux-x86_64': 'x86_64-unknown-linux-gnu',
    'Linux-aarch64': 'aarch64-unknown-linux-gnu',
    'Linux-arm64': 'aarch64-unknown-linux-gnu',
    'MINGW*-x86_64': 'x86_64-pc-windows-msvc',
    'MSYS*-x86_64': 'x86_64-pc-windows-msvc',
    'CYGWIN*-x86_64': 'x86_64-pc-windows-msvc',
  });
});

// The release publishes each build under the name its platform's job gives it
// (infra/scripts/release.sh), and installed Macs know the arm64 one by exactly this name.
test('each platform\'s file carries its architecture: two .dmgs never share a name', () => {
  const { build } = require('../package.json');
  assert.equal(build.dmg.artifactName, 'varic-${version}-${arch}.${ext}');
  assert.equal(build.linux.artifactName, 'varic-${version}-${arch}.${ext}');
  assert.deepEqual(build.mac.target, ['dmg']);
});

// ── the build's CLI gate ────────────────────────────────────────────────────

const PINS = { claude: '1.2.3', codex: '1.2.3', pi: '1.2.3' };

function stageClis(dir, suffix, body = '#!/bin/sh\necho 1.2.3\n') {
  for (const name of ['claude', 'codex', 'codex-code-mode-host']) fs.writeFileSync(path.join(dir, name + suffix), body, { mode: 0o755 });
}

// codex runs every tool call through `codex-code-mode-host`, found beside the codex binary.
// Without it each call fails with "failed to spawn code-mode host" while the turn still
// reports success — so the gate refuses a codex that has no runnable host next to it.
test('the CLI gate refuses a codex with no code-mode host beside it', (t) => {
  const dir = tmp(t, 'varic-clis-');
  stageClis(dir, '');
  fs.rmSync(path.join(dir, 'codex-code-mode-host'));
  assert.throws(() => assertBundledClis(dir, 'linux', {}, PINS), /codex-code-mode-host \(no file at /);
});

test('the CLI gate refuses a code-mode host that does not run', (t) => {
  const dir = tmp(t, 'varic-clis-');
  stageClis(dir, '.exe');
  fs.writeFileSync(path.join(dir, 'codex-code-mode-host.exe'), '#!/bin/sh\nexit 3\n', { mode: 0o755 });
  assert.throws(() => assertBundledClis(dir, 'win32', {}, PINS), /codex-code-mode-host \(present but did not run/);
});

test('the CLI gate on Windows wants <name>.exe: an extensionless bundle is refused', (t) => {
  const dir = tmp(t, 'varic-clis-');
  stageClis(dir, '');
  assert.doesNotThrow(() => assertBundledClis(dir, 'linux', {}, PINS));
  assert.throws(() => assertBundledClis(dir, 'win32', {}, PINS), /claude \(no file at .*claude\.exe\)/);
});

test('the CLI gate on Windows runs the .exe with SystemRoot and system32, and nothing else', (t) => {
  const dir = tmp(t, 'varic-clis-');
  // Stand-ins this machine can run: each prints the environment it was given.
  stageClis(dir, '.exe', '#!/bin/sh\necho "1.2.3 root=$SYSTEMROOT path=$PATH home=${HOME:-none}"\n');
  const lines = [];
  t.mock.method(console, 'log', (l) => lines.push(l));
  assertBundledClis(dir, 'win32', { SYSTEMROOT: 'D:\\Win', HOME: '/leaked' }, PINS);
  assert.equal(lines.length, 3);
  for (const l of lines) assert.match(l, /root=D:\\Win path=D:\\Win\\System32 home=none$/);
});

test('the CLI gate stays a hard gate on Windows: a CLI that does not run stops the build', (t) => {
  const dir = tmp(t, 'varic-clis-');
  stageClis(dir, '.exe', '#!/bin/sh\nexit 3\n');
  assert.throws(() => assertBundledClis(dir, 'win32', {}, PINS), /refusing to package[\s\S]*codex \(present but did not run/);
});

test('the CLI gate checks the bundled pi folder at its own pin', (t) => {
  const dir = tmp(t, 'varic-pi-');
  fs.writeFileSync(path.join(dir, 'pi'), '#!/bin/sh\necho 1.2.3\n', { mode: 0o755 });
  assert.doesNotThrow(() => assertBundledClis(dir, 'linux', {}, PINS, ['pi']));
  assert.throws(() => assertBundledClis(dir, 'linux', {}, { ...PINS, pi: '1.0.2' }, ['pi']),
    /pi \(reports "1\.2\.3", the pin is 1\.0\.2\)/);
});

test('the CLI gate refuses a bundled CLI that runs but is not at its pin', (t) => {
  const dir = tmp(t, 'varic-clis-');
  stageClis(dir, '');
  assert.throws(() => assertBundledClis(dir, 'linux', {}, { ...PINS, codex: '9.9.9' }),
    /codex \(reports "1\.2\.3", the pin is 9\.9\.9\)/);
});

test('the CLI gate\'s pins are cli_versions.env\'s, the file every plane reads', (t) => {
  assert.deepEqual(Object.keys(cliPins()), ['claude', 'codex', 'pi', 'rg', 'fd', 'mise']);
  const file = path.join(tmp(t, 'varic-pins-'), 'cli_versions.env');
  fs.writeFileSync(file, '# c\nCLAUDE_VERSION="1.0.0"\nCODEX_VERSION="2.0.0"\nAGENT_PI_VERSION="4.0.0"\nAGENT_RG_VERSION="5.0.0"\nAGENT_FD_VERSION="6.0.0"\nMISE_VERSION="2026.1.2"\n');
  assert.deepEqual(cliPins(file), { claude: '1.0.0', codex: '2.0.0', pi: '4.0.0', rg: '5.0.0', fd: '6.0.0', mise: '2026.1.2' });
  fs.writeFileSync(file, 'CLAUDE_VERSION="1.0.0"\n');
  assert.throws(() => cliPins(file), /no CODEX_VERSION/);
});

// ── the bash that runs the bundle scripts ───────────────────────────────────

test('bundle scripts run under Git Bash on Windows, never the WSL launcher in System32', () => {
  const env = { SystemRoot: 'C:\\Windows', Path: 'C:\\Windows\\System32;C:\\Windows;C:\\Program Files\\Git\\bin;C:\\tools' };
  const all = () => true; // a bash.exe in every dir, System32's first on PATH
  assert.equal(bashCommand('win32', env, all), 'C:\\Program Files\\Git\\bin\\bash.exe');
  assert.equal(bashCommand('win32', env, () => false), 'bash');
  assert.equal(bashCommand('darwin', env, all), 'bash');
});

// ── the installer ───────────────────────────────────────────────────────────

test('the Windows installer is per-user, x64, named like the other platforms\' files, with an icon that exists', () => {
  const { build } = require('../package.json');
  assert.deepEqual(build.win.target, [{ target: 'nsis', arch: ['x64'] }]);
  // perMachine is what raises the UAC prompt.
  assert.equal(build.nsis.perMachine, false);
  assert.equal(build.nsis.artifactName, 'varic-${version}-${arch}-setup.${ext}');
  const ico = fs.readFileSync(path.join(DESKTOP, build.win.icon));
  // ICONDIR: reserved 0, type 1 (icon), then the image count. A width byte of 0 means 256,
  // the size electron-builder refuses to go without.
  assert.deepEqual([ico.readUInt16LE(0), ico.readUInt16LE(2)], [0, 1]);
  const widths = Array.from({ length: ico.readUInt16LE(4) }, (_, i) => ico[6 + 16 * i] || 256);
  assert.ok(widths.includes(256) && widths.includes(16), `sizes ${widths}`);
});
