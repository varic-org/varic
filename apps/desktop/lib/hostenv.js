// Where the host's own child processes come from: the python source root, the
// interpreter, the bundled CLI/browser dirs, and the login-shell PATH probe they
// all share. Split out of main.js (docs/CONTRIBUTING.md §3b).
//
// NO ELECTRON — like every other module in lib/. `app.isPackaged` arrives as a
// plain `packaged` boolean, the same shape `buildconfig.resolveLane({ packaged })`
// already uses, so all of this stays requirable (and unit-testable) under a plain
// `node --test`.
const { execFileSync } = require('child_process');
const path = require('path');
const fs = require('fs');
const os = require('os');

// The app's own Python: the bundled relocatable CPython under resourcesPath/py-runtime
// (built by desktop/scripts/bundle-python.sh, shipped via extraResources), with the
// backend's and the worker's deps and NO dependency on system Python. A source run names
// its interpreter itself (lib/backend/launch.js `python`).
//
// python-build-standalone lays Windows out differently: `python.exe` at the root of the
// runtime, and no `bin/` at all. bundle-python.sh's PYBIN says the same thing in shell;
// test/windows_packaging.test.js holds the two together.
const pythonInRuntime = (platform) => (platform === 'win32' ? ['python.exe'] : ['bin', 'python3']);

function bundledPython(platform = process.platform) {
  return path.join(process.resourcesPath, 'py-runtime', ...pythonInRuntime(platform));
}

// Where the bundle scripts stage the CLIs in a source checkout. Overridable so the
// unit tests can point it at a temp dir (same escape hatch VARIC_PYTHON gives above).
function devCliBinDir() {
  return process.env.VARIC_CLI_BIN_DIR
    || path.resolve(__dirname, '..', 'build', 'claude-cli', 'bin');
}

// Dir holding the bundled `claude`/`codex` binaries (built by
// desktop/scripts/bundle-*.sh, shipped via extraResources). Prepended to the
// children's PATH so a bundled CLI wins over whatever the host has installed.
//
// DEV USES THE SAME DIR ON PURPOSE. It used to return undefined, so a source
// checkout drove whatever `claude`/`codex` happened to be on the developer's PATH —
// a different version from the one release ships, or (for codex) nothing at all,
// which surfaced as `spawn codex ENOENT` the moment someone clicked Connect. That is
// version drift between dev and release, so dev now resolves the pinned binaries
// `dev.sh` stages.
//
// Absent dir → undefined, which is exactly the old behaviour: the callers below
// fall back to the bare name on PATH rather than handing execve a path to nothing.
// VARIC_USE_SYSTEM_CLIS=1 opts out deliberately (testing a newer CLI before the pin
// is bumped) instead of by accident.
function claudeBinDir(packaged) {
  if (packaged) return path.join(process.resourcesPath, 'claude-cli', 'bin');
  if (process.env.VARIC_USE_SYSTEM_CLIS === '1') return undefined;
  const dir = devCliBinDir();
  return fs.existsSync(dir) ? dir : undefined;
}

// The command for one bundled CLI: an absolute path when the binary is really there,
// else the bare name for PATH to resolve. The existence check is the point — a dir
// that exists with a PARTIAL bundle (one script ran, another failed) would otherwise
// yield an absolute path to a missing file, which fails as ENOENT at spawn time
// instead of falling back to the system copy.
//
// AND THE EXISTENCE CHECK IS NOT ENOUGH ON WINDOWS. CreateProcess resolves an image
// by EXTENSION, not by content: a perfectly good PE staged as `claude` satisfies
// fs.existsSync, so this function hands back an absolute path, and the spawn then
// dies with ENOENT — the precise failure the guard exists to prevent, wearing the
// guard's own clothes, with the fallback to the system copy never firing because as
// far as the guard could tell the bundle was complete. (Git Bash execs the
// extensionless file happily, which is why bundle-*.sh and dev.sh both reported
// success over a bundle no child process could ever start.) So on win32 a staged CLI
// counts only under a suffix Windows will actually execute; bundle-*.sh stages it
// under exactly these.
const WIN_EXEC_EXTS = ['.exe', '.cmd', '.bat'];

function bundledCmd(packaged, name, platform = process.platform) {
  const dir = claudeBinDir(packaged);
  if (!dir) return name;
  const candidates = platform === 'win32'
    ? WIN_EXEC_EXTS.map((ext) => path.join(dir, name + ext))
    : [path.join(dir, name)];
  const found = candidates.find((c) => fs.existsSync(c));
  return found || name;
}

// Dir holding the bundled Playwright browsers (Chromium only, built by
// desktop/scripts/bundle-python.sh, shipped via extraResources). Passed to the server as
// PLAYWRIGHT_BROWSERS_PATH (lib/backend/launch.js). Dev: undefined.
function browsersPath(packaged) {
  return packaged ? path.join(process.resourcesPath, 'pw-browsers') : undefined;
}

// Resolve the user's login-shell PATH at most ONCE per process. It's identical
// across the server + every child spawn, and each probe runs the login
// shell synchronously on the main thread (up to a 5s timeout). Without caching,
// booting N projects costs N+1 probes — and a slow/hung shell rc costs N×5s of
// frozen UI. Cache the single result (success or failure) so it's paid once; a
// cached failure re-throws cheaply and resolveUserPath falls to its static
// fallback without re-spawning.
let _shellProbe; // undefined = not attempted; { out } on success; { err } on failure
function cachingExecFileSync(cmd, args, opts) {
  if (_shellProbe === undefined) {
    try { _shellProbe = { out: execFileSync(cmd, args, opts) }; }
    catch (err) { _shellProbe = { err }; }
  }
  if (_shellProbe.err) throw _shellProbe.err;
  return _shellProbe.out;
}

// Real deps for spawnargs.resolveUserPath. Only when packaged: a Finder-launched
// child inherits the stripped GUI PATH, so the children must discover
// the user's login-shell PATH to find their node/npm. In dev the child inherits
// the terminal PATH already, so we skip it (undefined = PATH untouched).
function userPathDeps(packaged) {
  if (!packaged) return undefined;
  return {
    shell: process.env.SHELL,
    execFileSync: cachingExecFileSync,
    platform: process.platform,
    homedir: os.homedir(),
    fs,
  };
}

// Used by the token capture (lib/ipc-connect.js, lib/backend/django.js): the guard in
// bundledCmd is what keeps a partial bundle from turning the Connect button into an ENOENT.
const claudeCmd = (packaged, platform) => bundledCmd(packaged, 'claude', platform);

// Where every Python the app starts writes its bytecode (PYTHONPYCACHEPREFIX). Never beside the
// code: __pycache__ written into a packaged app's Resources breaks its code signature
// (codesign: "a sealed resource is missing or invalid").
function pycacheDir(appDir) {
  return path.join(appDir, 'pycache');
}

module.exports = {
  bundledPython,
  claudeBinDir,
  devCliBinDir,
  bundledCmd,
  claudeCmd,
  browsersPath,
  cachingExecFileSync,
  userPathDeps,
  pycacheDir,
};
